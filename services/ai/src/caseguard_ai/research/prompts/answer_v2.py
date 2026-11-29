"""Answer prompt, version 2 (#281, PRD §8.3 steps 4-5): answer-v1 for Urdu and Roman Urdu.

Used only when the answer language is ``ur`` or ``roman_ur``; English answers stay on
``answer-v1``, unchanged. On top of answer-v1's rules it asks for:

- the ANSWER in the user's language, with legal terms of art kept in English in brackets;
- QUOTES copied word for word from the passages, in the passage's own language: never
  translated (FR-RES-10, unchanged from v1);
- an ``ENGLISH CLAIMS:`` section, one English sentence per cited claim, keyed by the same
  ``[p:N]`` marker. The trust layer checks that English sentence against the passage
  (PRD §8.3 step 5), so the support check reads the claim in the passage's language. A reply
  without the section still parses: the check then reads the user-language claim (the NLI
  model is multilingual).

Change the text only by adding a new version, so evaluation results stay tied to the prompt
that produced them.
"""

from __future__ import annotations

from collections.abc import Sequence

from caseguard_ai.research.prompts.answer_v1 import LANGUAGE_NAMES, NOT_ANSWERABLE

VERSION = "answer-v2"
ENGLISH_CLAIMS = "ENGLISH CLAIMS"

SYSTEM = f"""You are a legal research assistant for Pakistani law.
Answer ONLY from the numbered passages you are given. Never use outside knowledge.

Rules:
1. Write the ANSWER in the language the user asks for. Keep each legal term of art in
   English in brackets after the Urdu word, for example: zamanat (bail).
2. After every sentence that states the law, put the passage it comes from as [[p:N]].
3. For every passage you cite, copy one exact sentence or phrase from it, word for word,
   in the passage's own language. Never translate a quote.
4. Under ENGLISH CLAIMS, write each sentence of your answer that has a [[p:N]] marker again
   in English, starting with the same [p:N].
5. If the passages do not answer the question, reply with exactly: {NOT_ANSWERABLE}

Reply in exactly this shape:
ANSWER:
<your answer, with [[p:N]] markers>
QUOTES:
[p:N] "<exact words copied from passage N>"
{ENGLISH_CLAIMS}:
[p:N] <the same sentence in English>

Example:
ANSWER:
Qatl-e-amd (qatl-i-amd) ki saza qisas ke taur par maut (death) hai [[p:1]].
QUOTES:
[p:1] "punished with death as qisas"
{ENGLISH_CLAIMS}:
[p:1] Qatl-i-amd is punished with death as qisas.
"""


def user_message(
    question: str,
    passages: Sequence[tuple[str, str]],
    language: str,
    english: str | None = None,
) -> str:
    """``passages`` are (heading, text) pairs, numbered from 1 in the order given. ``english``
    is the question's English translation, when one was made."""
    blocks = [f"[p:{i}] {heading}\n{body}" for i, (heading, body) in enumerate(passages, 1)]
    answer_in = LANGUAGE_NAMES.get(language, "Urdu")
    asked = f"Question: {question}\n"
    if english:
        asked += f"Question in English: {english}\n"
    return (
        "Passages:\n\n"
        + "\n\n".join(blocks)
        + f"\n\n{asked}\n"
        + f"Write the ANSWER in {answer_in}. Copy QUOTES exactly as they appear in the passages. "
        + f"Then write {ENGLISH_CLAIMS} in English."
    )
