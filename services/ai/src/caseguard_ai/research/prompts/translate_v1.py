"""Question translation prompt, version 1 (#281, PRD §8.3 step 2).

An Urdu or Roman-Urdu question is translated to English before retrieval, so the sparse search
(English full-text) can match the statute text. Sent through ``ModelGateway.chat`` with the
``generation`` role and the request's allow-list. Written for 7-8B local models (NFR-19): one
task, one line out, a worked example. Change the text only by adding a new version, so
evaluation results stay tied to the prompt that produced them.
"""

from __future__ import annotations

import re

VERSION = "translate-v1"

LANGUAGE_NAMES = {"ur": "Urdu", "roman_ur": "Roman Urdu"}

SYSTEM = """You translate legal questions about Pakistani law into English.

Rules:
1. Reply with the English question only: one line, no notes, no answer.
2. Keep statute names, abbreviations and section numbers exactly as written
   (for example "PPC", "Cr.P.C.", "section 302", "489-F").
3. Use the usual English legal term for an Urdu legal word (zamanat = bail,
   saza = punishment, muahida = contract). Keep terms of art that Pakistani law writes
   in English letters, such as qatl-i-amd, qisas and diyat, as they are.

Example:
Question (Roman Urdu): Dafa 302 PPC ke tehat qatl-e-amd ki saza kya hai?
English: What is the punishment for qatl-i-amd under section 302 PPC?
"""


def user_message(question: str, language: str) -> str:
    name = LANGUAGE_NAMES.get(language, "Urdu")
    return f"Question ({name}): {question}\nEnglish:"


_PREFIX = re.compile(r"^\s*(?:english(?:\s+question)?|translation)\s*:\s*", re.I)


def parse(raw: str) -> str:
    """The English question from the model's reply; empty when there is none."""
    for line in raw.strip().splitlines():
        line = _PREFIX.sub("", line).strip().strip("\"'“”‘’").strip()
        if line:
            return line
    return ""
