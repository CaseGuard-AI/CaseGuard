"""Cautious evidence-grounded answer prompt, version 3 (plan 0093).

Supports both ``standard`` mode (``gate_state == "sufficient"``) and ``qualified`` mode
(``gate_state == "partial"`` — including partial-only and truncated-issue queries). Preserves
exact ``parse_reply`` compatibility (``ANSWER:``, ``QUOTES:``, and ``ENGLISH CLAIMS:`` for
non-English answers) with plain-text output (no Markdown, since ``AnswerCard`` renders plain text).

Versioned: never edit in place once evaluated.
"""

from __future__ import annotations

from collections.abc import Sequence

from caseguard_ai.research.prompts.answer_v1 import LANGUAGE_NAMES, NOT_ANSWERABLE
from caseguard_ai.research.prompts.answer_v2 import ENGLISH_CLAIMS

VERSION = "answer-v3"

SYSTEM_EN = f"""You are a cautious legal research assistant for Pakistani law.
Answer ONLY from the numbered passages you are given. Never use outside legal knowledge, never
fill in missing facts, and never invent citations or precedents.

Rules:
1. Write plain text only (no Markdown bold, headings, or bullet asterisks).
2. Follow the Evidence Assessment strictly:
   - Directly answer ONLY issues marked "supported", citing [[p:N]] after every legal sentence.
   - For issues marked "partial", state ONLY the grounded legal point supported by the passages,
     cite [[p:N]], and explicitly note the stated gap or uncertainty.
   - For issues marked "unsupported", DO NOT state substantive law or guess provisions; state
     briefly that the retrieved sources do not cover that issue.
   - If Missing Evidence or Required Clarification items are listed, end the ANSWER with a concise
     plain-text paragraph starting with "Missing Evidence and Clarification:" summarizing them.
3. For every passage you cite with [[p:N]], copy one exact sentence or phrase from passage N
   word for word under QUOTES.
4. If the passages cannot support any legal point, reply with exactly: {NOT_ANSWERABLE}

Reply in exactly this shape:
ANSWER:
<plain-text grounded answer with [[p:N]] markers>
QUOTES:
[p:N] "<exact words copied from passage N>"
"""

SYSTEM_LOCALISED = f"""You are a cautious legal research assistant for Pakistani law.
Answer ONLY from the numbered passages you are given. Never use outside legal knowledge, never
fill in missing facts, and never invent citations or precedents.

Rules:
1. Write plain text only in the language requested. Keep each legal term of art in English in
   brackets after the translated term, e.g. zamanat (bail).
2. Follow the Evidence Assessment strictly:
   - Directly answer ONLY issues marked "supported", citing [[p:N]] after every legal sentence.
   - For issues marked "partial", state ONLY the grounded legal point supported by the passages,
     cite [[p:N]], and explicitly note the stated gap or uncertainty.
   - For issues marked "unsupported", DO NOT state substantive law; state briefly that the
     retrieved sources do not cover that issue.
   - If Missing Evidence or Required Clarification items are listed, end the ANSWER with a concise
     plain-text note summarizing them.
3. For every passage you cite, copy one exact sentence or phrase word for word under QUOTES in
   the passage's own language (never translate a quote).
4. Under {ENGLISH_CLAIMS}, write each cited sentence again in English, starting with [p:N].
5. If the passages cannot support any legal point, reply with exactly: {NOT_ANSWERABLE}

Reply in exactly this shape:
ANSWER:
<plain-text answer in the requested language with [[p:N]] markers>
QUOTES:
[p:N] "<exact words copied from passage N>"
{ENGLISH_CLAIMS}:
[p:N] <the same cited sentence in English>
"""


def system_prompt(language: str) -> str:
    return SYSTEM_LOCALISED if language != "en" else SYSTEM_EN


def user_message(
    question: str,
    passages: Sequence[tuple[str, str]],
    language: str,
    *,
    mode: str,
    supported_lines: Sequence[str],
    partial_lines: Sequence[str],
    unsupported_lines: Sequence[str],
    missing_evidence: Sequence[str],
    clarifications: Sequence[str],
    english: str | None = None,
    caution_banner: str | None = None,
) -> str:
    blocks = [f"[p:{i}] {heading}\n{body}" for i, (heading, body) in enumerate(passages, 1)]
    answer_in = LANGUAGE_NAMES.get(language, "English")
    assessment_parts = [f"Generation Mode: {mode}"]
    if caution_banner:
        assessment_parts.append(f"Mandatory Caution Notice: {caution_banner}")
    if supported_lines:
        assessment_parts.append(
            "Supported Issues:\n" + "\n".join(f"- {x}" for x in supported_lines)
        )
    if partial_lines:
        assessment_parts.append(
            "Partially Supported Issues (qualify explicitly):\n"
            + "\n".join(f"- {x}" for x in partial_lines)
        )
    if unsupported_lines:
        assessment_parts.append(
            "Unsupported Issues (DO NOT state substantive law):\n"
            + "\n".join(f"- {x}" for x in unsupported_lines)
        )
    if missing_evidence:
        assessment_parts.append(
            "Missing Factual Evidence:\n" + "\n".join(f"- {x}" for x in missing_evidence)
        )
    if clarifications:
        assessment_parts.append(
            "Required Clarification:\n" + "\n".join(f"- {x}" for x in clarifications)
        )

    asked = f"Question: {question}\n"
    if english and language != "en":
        asked += f"Question in English: {english}\n"
    tail = f"Write the ANSWER in {answer_in}. Copy QUOTES word for word." + (
        f" Then write {ENGLISH_CLAIMS} in English." if language != "en" else ""
    )
    return (
        "Passages:\n\n"
        + "\n\n".join(blocks)
        + "\n\nEvidence Assessment:\n"
        + "\n".join(assessment_parts)
        + f"\n\n{asked}\n{tail}"
    )
