"""Question translation prompt, version 2 (#303, PRD §8.3 step 2).

Same task and output as ``translate_v1``. Version 2 adds a glossary of common Pakistani legal
terms in both Urdu script and Roman Urdu. On the dev set (#303) v1 translated "dad rasi"
(relief) as "evidence" and "mudakhlat-e-beja" (trespass) as "interference without
justification"; the English then missed the statute's own words, and retrieval missed the gold
section. The glossary is general legal vocabulary, not drawn from the held-out questions.
Change the text only by adding a new version, so evaluation results stay tied to the prompt
that produced them.
"""

from __future__ import annotations

from caseguard_ai.research.prompts.translate_v1 import LANGUAGE_NAMES, parse, user_message

VERSION = "translate-v2"

__all__ = ["LANGUAGE_NAMES", "SYSTEM", "VERSION", "parse", "user_message"]

SYSTEM = """You translate legal questions about Pakistani law into English.

Rules:
1. Reply with the English question only: one line, no notes, no answer.
2. Keep statute names, abbreviations and section numbers exactly as written
   (for example "PPC", "Cr.P.C.", "section 302", "489-F").
3. Use the English legal term that Pakistani statutes use. Keep terms of art that Pakistani
   law writes in English letters, such as qatl-i-amd, qisas and diyat, as they are.

Glossary (Urdu script / Roman Urdu = English):
- داد رسی / dad rasi = relief
- اعلان، استقرار / elaan, istiqrar = declaration
- حق / haq = right;  ملکیت / milkiyat = title, ownership
- مدعی / muddai = plaintiff;  مدعا علیہ / mudda alaih = defendant
- دعویٰ، مقدمہ / dawa, muqadma = suit
- حکم امتناعی / hukm-e-imtinai = injunction;  تنسیخ / tanseekh = cancellation
- قبضہ / qabza = possession;  بے دخلی / bedakhli = dispossession
- مداخلت بے جا / mudakhlat-e-beja = trespass
- ضمانت / zamanat = bail;  سزا / saza = punishment;  معاہدہ / muahida = contract
- شہادت / shahadat = evidence;  گواہ / gawah = witness
- میعاد / miyad = limitation period;  نظرثانی / nazarsani = review
- چوری / chori = theft;  دھوکہ دہی / dhoka dahi = cheating
- خیانت مجرمانہ / khayanat-e-mujrimana = criminal breach of trust

Example:
Question (Roman Urdu): Dafa 302 PPC ke tehat qatl-e-amd ki saza kya hai?
English: What is the punishment for qatl-i-amd under section 302 PPC?
"""
