"""Read the model's reply (prompts ``answer-v1``, ``answer-v2``) into an answer, its markers,
its quotes and, for answer-v2, the English gloss of each cited claim (#281).

Lenient where small models drift (extra spaces, a missing "ANSWER:" line, curly quotes), strict
where it matters: a passage number is only ever taken from a ``[[p:N]]`` marker, and a quote
only from a ``[p:N]`` line, so nothing is guessed.

The ``ENGLISH CLAIMS:`` section (answer-v2) is optional. Its ``[p:N] <sentence>`` lines go to
the markers of passage N in order: the first gloss line for N to the first marker for N, and
so on. A line may start with several markers (``[p:1] [p:2] ...``) when one sentence cites
several passages. A marker with no gloss line keeps ``gloss=None``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from caseguard_ai.research.prompts.answer_v1 import NOT_ANSWERABLE

MARKER = re.compile(r"\[\[\s*p\s*:\s*(\d+)\s*\]\]")
_QUOTE_LINE = re.compile(r"^\s*\[\s*p\s*:\s*(\d+)\s*\]\s*[:\-]?\s*(.+?)\s*$")
_SECTION = re.compile(r"^\s*(ANSWER|QUOTES|ENGLISH\s+CLAIMS)\s*:\s*$", re.I | re.M)
_GLOSS_LINE = re.compile(r"^\s*((?:\[{1,2}\s*p\s*:\s*\d+\s*\]{1,2}[\s,]*)+)[:\-]?\s*(.+?)\s*$")
_GLOSS_KEY = re.compile(r"p\s*:\s*(\d+)")
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


@dataclass(frozen=True)
class Marker:
    start: int  # offset of the marker in Reply.text
    end: int
    passage: int  # 1-based, as shown to the model
    claim: str  # the sentence the marker supports, without markers
    gloss: str | None = None  # the claim in English (answer-v2's ENGLISH CLAIMS), if given


@dataclass
class Reply:
    answerable: bool
    text: str = ""
    markers: list[Marker] = field(default_factory=list)
    quotes: dict[int, str] = field(default_factory=dict)
    glosses: dict[int, list[str]] = field(default_factory=dict)  # passage → English claims


def _parts(raw: str) -> dict[str, str]:
    """Each section by its heading ("ANSWER", "QUOTES", "ENGLISH CLAIMS"). Without headings,
    everything is the answer."""
    parts: dict[str, str] = {}
    matches = list(_SECTION.finditer(raw))
    if not matches:
        return {"ANSWER": raw.strip()}
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(raw)
        parts.setdefault(" ".join(m.group(1).upper().split()), raw[m.end() : end].strip())
    return parts


def _sections(raw: str) -> tuple[str, str]:
    """(answer part, quotes part). Without headings, everything is the answer."""
    parts = _parts(raw)
    return parts.get("ANSWER", ""), parts.get("QUOTES", "")


def _glosses(part: str) -> dict[int, list[str]]:
    """The ENGLISH CLAIMS lines, by passage number, in the order written."""
    out: dict[int, list[str]] = {}
    for line in part.splitlines():
        m = _GLOSS_LINE.match(line)
        if not m:
            continue
        sentence = " ".join(MARKER.sub("", m.group(2)).strip().strip('"“”').split())
        sentence = re.sub(r"\s+([.,;:!?])", r"\1", sentence)
        if not sentence:
            continue
        for n in dict.fromkeys(int(k) for k in _GLOSS_KEY.findall(m.group(1))):
            out.setdefault(n, []).append(sentence)
    return out


def _claim(text: str, start: int, end: int) -> str:
    """The sentence around a marker, with every marker removed."""
    left = max((m.end() for m in _SENTENCE_END.finditer(text, 0, start)), default=0)
    right_match = _SENTENCE_END.search(text, end)
    right = right_match.start() if right_match else len(text)
    sentence = " ".join(MARKER.sub("", text[left:right]).split())
    return re.sub(r"\s+([.,;:!?])", r"\1", sentence)


def answer_text(raw: str) -> str:
    """The reply's ANSWER part with every marker removed: drafting's text when nothing is
    cited (#212). ``NOT_ANSWERABLE`` gives an empty text."""
    if NOT_ANSWERABLE in raw.upper():
        return ""
    answer, _ = _sections(raw)
    return re.sub(r"[ \t]+([.,;:])", r"\1", MARKER.sub("", answer)).strip()


def parse_reply(raw: str) -> Reply:
    if raw.strip().upper().startswith(NOT_ANSWERABLE) or NOT_ANSWERABLE in raw.upper():
        return Reply(answerable=False)
    parts = _parts(raw)
    answer, quotes_part = parts.get("ANSWER", ""), parts.get("QUOTES", "")
    glosses = _glosses(parts.get("ENGLISH CLAIMS", ""))
    quotes: dict[int, str] = {}
    for line in quotes_part.splitlines():
        m = _QUOTE_LINE.match(line)
        if m:
            quotes.setdefault(int(m.group(1)), m.group(2))
    markers: list[Marker] = []
    seen: dict[int, int] = {}  # how many markers of each passage came before
    for m in MARKER.finditer(answer):
        n = int(m.group(1))
        k = seen.get(n, 0)
        seen[n] = k + 1
        own = glosses.get(n, [])
        gloss = own[k] if k < len(own) else None
        markers.append(Marker(m.start(), m.end(), n, _claim(answer, m.start(), m.end()), gloss))
    if not answer or not markers:
        # An answer with no citations at all cannot be shown as a legal answer (FR-RES-5).
        return Reply(answerable=False)
    return Reply(answerable=True, text=answer, markers=markers, quotes=quotes, glosses=glosses)
