"""Citation parsing for the graph build (#210, plan 0093, FR-GRAPH-1). Pure functions, no DB.

- **Law-report citations** ("2019 SCMR 984", "PLD 2023 SC 1").
- **Section references** for all Pakistani seed statutes (``CrPC``, ``PPC``, ``CPC``, ``QSO``,
  ``CA``, ``SRA``, ``LA``, ``Constitution``, ``PTLA``, ``FRDLA``), including compound lists
  ("ss. 302, 324, 34 PPC", "u/s 302/34 PPC", "sections 10 and 23 of the Contract Act") and
  act-first phrasing ("PPC s. 302", "Contract Act, 1872, section 10").
- **Unified section key normalization** (`canonical_section_number`): strips spaces and hyphens
  ("489-F", "489F", "489 f" -> "489F") so citation edges and amendment edges meet on the exact
  same ``section`` node.
- **Canonical court normalization** (`normalise_court`): maps aliases to stable ``court`` nodes.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# Pakistani law-report citations: 2019 SCMR 984, PLD 2023 FSC 301, 2021 PTD 484 (collector).
CITATION = re.compile(
    r"\b(?:PLD\s+((?:1[89]|20)\d{2})|((?:1[89]|20)\d{2})\s+"
    r"(?:PLD|SCMR|CLC|YLR|MLD|PCr\.?\s?LJ|PLJ|PTD|CLD|PLC|SBLR|TAX|GBLR))"
    r"(?:\s*\(?[A-Za-z .]{0,24}\)?)?\s*\d+\b"
)


def find_citations(text: str | None, limit: int = 200) -> list[str]:
    """Law-report citations in ``text``, in order, each once (as normalised)."""
    if not text:
        return []
    found: dict[str, str] = {}
    for match in CITATION.finditer(text):
        value = " ".join(match.group(0).split())
        found.setdefault(normalise_citation(value), value)
        if len(found) >= limit:
            break
    return list(found.values())


def normalise_citation(value: str) -> str:
    """One spelling per citation: upper case, no dots or brackets, single spaces, and no spaces
    inside a report name ("P Cr. L J" and "PCr.LJ" are both "PCRLJ")."""
    s = re.sub(r"[.()\[\],]", " ", value.upper())
    s = " ".join(s.split())
    return re.sub(r"(?<=[A-Z]) (?=[A-Z])", "", s)


def normalise_case_number(value: str) -> str:
    """A case number for matching only: upper case, letters and digits, '/' kept."""
    return re.sub(r"[^A-Z0-9/]", "", value.upper())


def canonical_section_number(section_id: str) -> str:
    """One canonical spelling per section number ("489-F", "489F", "489 f" -> "489F").
    Preserves CPC Order/Rule syntax ("O.XXI.r.60") intact."""
    s = section_id.strip()
    if s.startswith("O."):
        return s
    return re.sub(r"[\s\-]", "", s).upper()


# ── courts ──────────────────────────────────────────────────────────────────────────────────

_COURT_ALIASES: tuple[tuple[str, str, re.Pattern[str]], ...] = (
    (
        "SC",
        "Supreme Court of Pakistan",
        re.compile(r"\b(?:supreme\s+court(?:\s+of\s+pakistan)?|sc|scp)\b", re.I),
    ),
    ("FSC", "Federal Shariat Court", re.compile(r"\b(?:federal\s+shariat\s+court|fsc)\b", re.I)),
    (
        "SHC",
        "Sindh High Court",
        re.compile(r"\b(?:(?:high\s+court\s+of\s+sindh|sindh\s+high\s+court)|shc)\b", re.I),
    ),
    ("LHC", "Lahore High Court", re.compile(r"\b(?:lahore\s+high\s+court|lhc)\b", re.I)),
    ("IHC", "Islamabad High Court", re.compile(r"\b(?:islamabad\s+high\s+court|ihc)\b", re.I)),
    ("PHC", "Peshawar High Court", re.compile(r"\b(?:peshawar\s+high\s+court|phc)\b", re.I)),
    (
        "BHC",
        "Balochistan High Court",
        re.compile(
            r"\b(?:(?:high\s+court\s+of\s+balochistan|balochistan\s+high\s+court)|bhc)\b", re.I
        ),
    ),
)


def normalise_court(court: str | None) -> tuple[str, str] | None:
    """Return ``(canonical_key, canonical_label)`` for a court string, or ``None`` if empty."""
    if not court or not court.strip():
        return None
    cleaned = " ".join(court.split()).strip()
    for code, label, pat in _COURT_ALIASES:
        if pat.search(cleaned):
            return (f"court:{code}", label)
    slug = re.sub(r"[^a-z0-9]+", "_", cleaned.lower()).strip("_")
    return (f"court:{slug}", cleaned) if slug else None


# ── sections ───────────────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Code:
    abbreviation: str  # the canonical label's suffix
    title_pattern: str  # SQL ILIKE pattern for the statute's title in corpus.documents
    aliases: tuple[str, ...]  # regex alternatives, matched case-insensitively


CODES: tuple[Code, ...] = (
    Code(
        "CrPC",
        "Code of Criminal Procedure%",
        (r"Cr\.?\s?P\.?\s?C\.?", r"Code\s+of\s+Criminal\s+Procedure(?:,?\s*1898)?"),
    ),
    Code(
        "PPC",
        "Pakistan Penal Code%",
        (r"P\.?\s?P\.?\s?C\.?", r"Pakistan\s+Penal\s+Code(?:,?\s*1860)?"),
    ),
    Code(
        "CPC",
        "Code of Civil Procedure%",
        (r"C\.?\s?P\.?\s?C\.?", r"Code\s+of\s+Civil\s+Procedure(?:,?\s*1908)?"),
    ),
    Code(
        "QSO",
        "Qanun-e-Shahadat%",
        (r"Q\.?\s?S\.?\s?O\.?", r"Qanun-?\s?e-?\s?Shahadat(?:\s+Order)?(?:,?\s*1984)?"),
    ),
    Code(
        "CA",
        "%Contract Act%",
        (r"(?:the\s+)?(?:Pakistan\s+)?Contract\s+Act(?:,?\s*1872)?",),
    ),
    Code(
        "SRA",
        "%Specific Relief Act%",
        (r"(?:the\s+)?Specific\s+Relief\s+Act(?:,?\s*1877)?",),
    ),
    Code(
        "PTLA",
        "%Professions Tax Limitation Act%",
        (r"(?:the\s+)?Professions?\s+Tax\s+Limitation\s+Act(?:,?\s*1941)?",),
    ),
    Code(
        "FRDLA",
        "%Fiscal Responsibility and Debt Limitation Act%",
        (r"(?:the\s+)?Fiscal\s+Responsibility\s+and\s+Debt\s+Limitation\s+Act(?:,?\s*2005)?",),
    ),
    Code(
        "LA",
        "%Limitation Act%",
        (r"(?:the\s+)?Limitation\s+Act(?:,?\s*1908)?",),
    ),
    Code(
        "Constitution",
        "%Constitution of the Islamic Republic of Pakistan%",
        (
            r"(?:the\s+)?Constitution(?:\s+of\s+(?:the\s+)?Islamic\s+Republic\s+of\s+Pakistan)?(?:,?\s*1973)?",
        ),
    ),
)

_BY_ABBREVIATION = {c.abbreviation.upper(): c for c in CODES}
_ALIASES = "|".join(f"(?P<c{i}>{'|'.join(c.aliases)})" for i, c in enumerate(CODES))
_KW = r"(?:sections?|ss?\.|u/s\.?|art(?:icle)?s?\.?)"
_ONE = r"\d{1,4}(?:-?[A-Z](?![a-z]))?"
_SUB = r"(?:\s*\(\s*\w{1,4}\s*\))*"
_JOIN = (
    r"\s*(?:,\s*(?:and\s+)?|/|&|and\b|(?:read\s+with|r/w)\s*(?:(?:sections?|ss?\.|u/s\.?)\s*)?)\s*"
)
_ONE_RE = re.compile(_ONE, re.I)
_SUB_RE = re.compile(r"\(\s*\w{1,4}\s*\)")
_NUM_LIST = rf"(?P<num>{_ONE}{_SUB}(?:{_JOIN}{_ONE}{_SUB})*)"

# Number-first: "ss. 302, 324, 34 PPC", "u/s 302/34 PPC", "sections 10 and 23 of the Contract Act"
SECTION = re.compile(
    rf"\b(?P<kw>{_KW})\s*{_NUM_LIST}\s*,?\s*(?:of\s+(?:the\s+)?)?(?:{_ALIASES})(?![A-Za-z])",
    re.I,
)

# Act-first: "Contract Act, 1872, section 10", "PPC s. 302/34"
SECTION_ACT_FIRST = re.compile(
    rf"(?<![A-Za-z])(?:{_ALIASES})\s*,?\s*\(?(?P<kw>{_KW})\s*{_NUM_LIST}",
    re.I,
)


@dataclass(frozen=True)
class SectionRef:
    label: str  # "s.497 CrPC", "Art.199 Constitution"
    code: Code


def _label(keyword: str, number: str, code: Code) -> str:
    article = keyword.lower().startswith("art") or code.abbreviation == "Constitution"
    prefix = "Art." if article else "s."
    return f"{prefix}{canonical_section_number(number)} {code.abbreviation}"


def _expand_numbers(raw_num_group: str) -> list[str]:
    without_subs = _SUB_RE.sub("", raw_num_group)
    return _ONE_RE.findall(without_subs)


def find_sections(text: str | None, limit: int = 200) -> list[SectionRef]:
    """Section references to known codes in ``text``, in order, each once (expanding compound lists)."""
    if not text:
        return []
    num_first = list(SECTION.finditer(text))
    covered_spans = [(m.start(), m.end()) for m in num_first]

    def _overlaps(start: int, end: int) -> bool:
        return any(not (end <= s or start >= e) for s, e in covered_spans)

    act_first = [
        m for m in SECTION_ACT_FIRST.finditer(text) if not _overlaps(m.start("num"), m.end("num"))
    ]
    matches = sorted([*num_first, *act_first], key=lambda m: m.start())

    found: dict[str, SectionRef] = {}
    for match in matches:
        code = next(c for i, c in enumerate(CODES) if match.group(f"c{i}"))
        kw = match.group("kw")
        for num in _expand_numbers(match.group("num")):
            ref = SectionRef(_label(kw, num, code), code)
            found.setdefault(ref.label, ref)
            if len(found) >= limit:
                return list(found.values())
    return list(found.values())


def parse_section_label(value: str) -> SectionRef | None:
    """A user's section filter ("s.497 CrPC", "section 497 Cr.P.C.") as its canonical label, or
    None when it names no known code."""
    found = find_sections(value, limit=1)
    if found:
        return found[0]
    m = re.fullmatch(r"\s*(s|art)\.?\s*(\d{1,4}(?:-?[A-Z])?)\s+(\w+)\s*", value, re.I)
    if m and m.group(3).upper() in _BY_ABBREVIATION:
        code = _BY_ABBREVIATION[m.group(3).upper()]
        return SectionRef(_label(m.group(1), m.group(2), code), code)
    return None
