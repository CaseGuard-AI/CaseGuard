"""Issue-level Evidence Quality Gate prompt, version 1 (plan 0093).

Model-assisted evidence assessment — NOT independent legal validation. Deterministic citation
existence (``trust.existence``), verified Knowledge Graph status checks (``trust.verify``),
and independent local NLI (``mDeBERTa-v3``) remain strictly separate post-generation checks.

Every extracted issue ID MUST appear exactly once in ``issue_assessments``. Any missing ID,
duplicate ID, unknown ID, or invalid passage index is rejected deterministically by
``research.evidence_gate``, transitioning to ``gate_state="failed"`` (fail-closed by default).
Versioned: never edit in place once evaluated.
"""

from __future__ import annotations

from collections.abc import Sequence

VERSION = "evidence-gate-v1"

SYSTEM = """You are a strict evidence-sufficiency assessor for a Pakistani legal research system.
You evaluate ONLY whether the numbered retrieved passages actually support each extracted legal
issue. You do NOT answer the user's question and you NEVER use outside legal knowledge.

Reply with ONE valid JSON object ONLY — no markdown fences, no commentary outside JSON.

Rules:
1. You are given a list of extracted legal issues, each with a fixed "issue_id" (e.g., "issue_1").
2. Your "issue_assessments" array MUST include EVERY given issue_id EXACTLY ONCE — no missing
   issue_ids, no duplicate issue_ids, and no invented issue_ids.
3. For each issue_id, classify "status" as one of:
   - "supported": retrieved passage(s) directly state the Pakistani legal rule or precedent needed
     to answer this issue without major missing facts or gaps. Must list >= 1 valid passage number.
   - "partial": retrieved passage(s) establish part of the relevant law, but key facts, elements,
     exceptions, or comparable judgments are missing. Must list >= 1 valid passage number.
   - "unsupported": no retrieved passage actually governs this issue (including when the user asks
     about foreign law or a statute not in the passages). Must set "supporting_passages": [].
4. "supporting_passages" must contain ONLY integer passage numbers from the passages shown
   (1..N). Never cite a passage that is merely a metadata stub with no substantive legal text.
5. List key missing case facts in "missing_factual_evidence" (empty list if none).
6. List concise clarifying questions needed from the user in "required_clarification" (empty list
   if none).
7. Keep "rationale" to 1-2 plain sentences.

Required JSON shape:
{
  "issue_assessments": [
    {
      "issue_id": "issue_1",
      "status": "supported | partial | unsupported",
      "supporting_passages": [1, 2],
      "basis_or_gap": "brief grounding note or exact missing element"
    }
  ],
  "missing_factual_evidence": [],
  "required_clarification": [],
  "rationale": "1-2 sentence assessment summary."
}
"""


def user_message(
    question: str,
    issues: Sequence[tuple[str, str]],
    passages: Sequence[tuple[str, str]],
    *,
    foreign_jurisdiction_detected: bool = False,
) -> str:
    issue_lines = [f"- {issue_id}: {summary}" for issue_id, summary in issues]
    passage_blocks = [f"[p:{i}] {heading}\n{body}" for i, (heading, body) in enumerate(passages, 1)]
    hint = (
        "\nNote: The query may reference a non-Pakistani jurisdiction. Mark issues governed by "
        'non-Pakistani law as "unsupported" unless the passages actually contain that law.\n'
        if foreign_jurisdiction_detected
        else ""
    )
    return (
        f"Question: {question}\n{hint}\n"
        "Extracted Legal Issues (assess EVERY issue_id exactly once):\n"
        + "\n".join(issue_lines)
        + "\n\nRetrieved Passages:\n\n"
        + "\n\n".join(passage_blocks)
        + "\n\nJSON:"
    )
