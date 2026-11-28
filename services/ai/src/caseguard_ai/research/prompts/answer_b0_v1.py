"""B0 answer prompt, version 1 (#276, PRD §11): the LLM-only baseline, with no passages.

The model answers from what it already knows and names the act and section in the text, so the
evaluation can parse its citations (``eval.run.mentioned_sections``). Nothing here is ever shown
to a user: B0 exists only to measure what retrieval and the trust layer add. Change the text only
by adding a new version, so evaluation results stay tied to the prompt that produced them.
"""

from __future__ import annotations

from caseguard_ai.research.prompts.answer_v1 import LANGUAGE_NAMES, NOT_ANSWERABLE

VERSION = "answer-b0-v1"

SYSTEM = f"""You are a legal research assistant for Pakistani law.
Answer the question from your own knowledge of Pakistani statutes.

Rules:
1. Name the statute and section for every statement of the law, written as
   "section N of the <Act name>" (for example "section 302 of the Pakistan Penal Code").
2. Quote the section's words where you remember them exactly.
3. If you do not know which Pakistani statute answers the question, reply with exactly:
   {NOT_ANSWERABLE}

Reply in exactly this shape:
ANSWER:
<your answer, naming the act and section>

Example:
ANSWER:
Under section 302 of the Pakistan Penal Code, qatl-i-amd is punishable with death as qisas.
"""


def user_message(question: str, language: str) -> str:
    answer_in = LANGUAGE_NAMES.get(language, "English")
    return f"Question: {question}\n\nWrite the ANSWER in {answer_in}."
