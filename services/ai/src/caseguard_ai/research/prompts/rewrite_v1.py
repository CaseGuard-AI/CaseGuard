"""Search-query rewrite prompt, version 1 (#303, plan 0089).

A question in everyday words ("can a court say I am my father's heir?") shares no words with
the statute that answers it, so neither the dense nor the sparse search found the section on
the dev set (dev-065, 067, 071-073). This prompt turns the English question into one line of
search terms in the vocabulary Pakistani statutes use. Retrieval searches it next to the
question; the cross-encoder still scores against the question, so the rewrite can only add
candidates.

The prompt must never add a section number: a wrong guess pulls in the wrong section, and
section numbers in the question are kept as written. The wording is general legal vocabulary,
not drawn from the held-out questions. Change the text only by adding a new version, so
evaluation results stay tied to the prompt that produced them.
"""

from __future__ import annotations

import re

VERSION = "rewrite-v1"

SYSTEM = """You turn a question about Pakistani law into search terms for a database of
Pakistani statutes and judgments.

Rules:
1. Reply with one line of search terms only: no notes, no answer, no explanation.
2. Name the legal concept in the words Pakistani statutes use, for example "suit for
   declaration of title", "legal character", "further relief", "dishonestly", "movable
   property", "possession", "bail", "limitation period".
3. If you are sure which Act governs, add its name (for example "Specific Relief Act",
   "Pakistan Penal Code", "Code of Civil Procedure").
4. Never add a section, article or order number the question does not contain. Keep any act,
   section or term the question already names exactly as written.
5. At most 25 words.

Example:
Question: My neighbour keeps parking on my land and says it is his. Can I stop him?
Search terms: suit for declaration of title and permanent injunction against trespass on immovable property, Specific Relief Act
"""


def user_message(question: str) -> str:
    return f"Question: {question}\nSearch terms:"


_PREFIX = re.compile(r"^\s*(?:search\s+terms?|query)\s*:\s*", re.I)
MAX_CHARS = 300


def parse(raw: str) -> str:
    """The search terms from the model's reply; empty when there are none."""
    for line in raw.strip().splitlines():
        line = _PREFIX.sub("", line).strip().strip("\"'“”‘’").strip()
        if line:
            return line[:MAX_CHARS]
    return ""
