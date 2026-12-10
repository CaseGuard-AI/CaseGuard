"""Legal issue extraction and multi-query prompt, version 1 (plan 0093).

Turns an English Pakistani-law question or natural-language incident description into:
- structured legal issues with explicit detection count and omission signaling (never silently
  truncating complex multi-issue scenarios),
- separately typed entity mentions (statutes, sections, jurisdictions, legal concepts),
- focused statute retrieval queries (up to 3) and judgment retrieval queries (up to 2).

The prompt must never invent section numbers absent from the user's question (enforced again
deterministically in ``research.issue_extract``). Versioned: never edit in place once evaluated.
"""

from __future__ import annotations

VERSION = "issue-extract-v1"

SYSTEM = """You analyse a Pakistani legal question or incident description for a legal-research
retrieval engine. Reply with ONE valid JSON object ONLY — no markdown fences, no prose before
or after the JSON.

Task:
1. Classify query_type as one of:
   - "direct_statute": asks directly about a statutory provision, definition, punishment, or rule.
   - "incident_scenario": describes facts/events and asks what legal proceedings, offences,
     remedies, or defences may apply.
   - "procedural_or_precedent": asks about court procedure, jurisdiction, or case-law precedent.
2. Identify every distinct legal issue raised by the user.
   - Set total_issues_detected to the TOTAL number of distinct legal issues you found.
   - Put the top 1 to 4 most central issues in "issues" (short, specific phrases).
   - If total_issues_detected > 4, list the remaining omitted issue summaries in
     "omitted_issue_summaries" and set "issues_truncated": true and
     "needs_scope_clarification": true. Otherwise set "issues_truncated": false and
     "omitted_issue_summaries": [].
3. Extract entities into separate lists under "extracted_entities":
   - "statutes": Act/Code names explicitly mentioned or clearly governing.
   - "sections": ONLY section/article/order numbers that explicitly appear in the user's question.
     NEVER guess or invent a section number.
   - "jurisdictions": Jurisdictions mentioned or implied (e.g., ["Pakistan"], or ["UK"] if the
     user explicitly asks about foreign law).
   - "legal_concepts": up to 8 Pakistani statutory/case-law legal terms of art.
4. Generate focused English retrieval queries:
   - "statute_queries": 1 to 3 queries using Pakistani statutory vocabulary, each tagged with the
     0-based indices of issues it targets ("issue_indices"). NEVER add section numbers that did
     not appear in the user's question.
   - "judgment_queries": 0 to 2 queries targeting Pakistani court judgments / case law on the
     factual pattern or legal doctrine, each with "issue_indices".

Required JSON shape:
{
  "query_type": "incident_scenario",
  "total_issues_detected": 3,
  "issues": [
    "Criminal liability for intentional physical hurt or assault",
    "Availability of consent as a defence in sport",
    "Initiation of criminal proceedings (FIR or private complaint)"
  ],
  "issues_truncated": false,
  "omitted_issue_summaries": [],
  "needs_scope_clarification": false,
  "extracted_entities": {
    "statutes": ["Pakistan Penal Code", "Code of Criminal Procedure"],
    "sections": [],
    "jurisdictions": ["Pakistan"],
    "legal_concepts": ["voluntarily causing hurt", "assault", "consent", "FIR"]
  },
  "statute_queries": [
    {"issue_indices": [0, 1], "query": "voluntarily causing hurt intentional injury consent defence Pakistan Penal Code"},
    {"issue_indices": [2], "query": "registration of FIR cognizable offence private complaint Code of Criminal Procedure"}
  ],
  "judgment_queries": [
    {"issue_indices": [0, 1], "query": "deliberate physical injury assault hurt intention defence Pakistani judgment"}
  ]
}
"""


def user_message(question: str) -> str:
    return f"Question: {question}\nJSON:"
