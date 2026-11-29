"""Which language a question is written in (PRD §8.3 step 1, FR-LANG-1, #281).

    detect("What is the punishment for theft?")  → "en"
    detect("چوری کی سزا کیا ہے؟")                 → "ur"
    detect("Chori ki saza kya hai?")             → "roman_ur"

- **Urdu script** is read from the letters themselves: a question whose letters are mostly in
  the Arabic Unicode blocks is Urdu, even with "PPC" or "302" in Latin script inside it.
- **Roman Urdu** is Urdu in Latin letters, so nothing in the alphabet tells it apart. It is
  told apart by its words: a curated list of the Roman-Urdu function words ("hai", "kya", "ki",
  "ke", "mein", "nahi" ...) and common legal words ("saza", "zamanat", "jurm", "adalat" ...)
  that never occur in English. A question is Roman Urdu when at least ``MIN_HITS`` of its words,
  and at least ``MIN_SHARE`` of them, are on the list.
- The list leaves out every word an English legal question also uses: "is", "to", "me", "par",
  "main", "se" (from "per se"), and the Urdu terms of art Pakistani lawyers write in English
  ("qatl-i-amd", "qisas", "diyat", "Qanun-e-Shahadat"), so those questions stay English.
- A language the caller sets always wins over this guess (``research.answer.generate``).

Deterministic and model-free: no call, no download, so it runs on every question.
"""

from __future__ import annotations

import re
from typing import Final, Literal

Language = Literal["en", "ur", "roman_ur"]
EN: Final = "en"
UR: Final = "ur"
ROMAN_UR: Final = "roman_ur"

# Letters in the Arabic, Arabic Supplement and the two presentation-form blocks: Urdu script.
_ARABIC = re.compile(r"[؀-ۿݐ-ݿﭐ-﷿ﹰ-﻿]")
_LETTER = re.compile(r"[^\W\d_]", re.UNICODE)
URDU_SCRIPT_SHARE = 0.5  # of the letters

_WORD = re.compile(r"[a-z]+")
MIN_HITS = 2
MIN_SHARE = 0.25  # of the words

# Common Roman-Urdu words, in the spellings people type. Nothing here is an English word.
ROMAN_URDU_WORDS: Final = frozenset(
    """
    hai hain tha thi thay hota hoti hote hotay hona hone honay hoga hogi honge
    karna karne karnay karta karti karte kartay karein karen kiya kia kiye kiyay gaya gayi
    gai gaye jata jati jate jaye jana janay sakta sakti sakte saktay saktey sakein sakain
    dena dene denay deta deti dete diya diye lene lenay leta leti liya liye lye liyay milna
    milne milnay milta milti mila chahiye chahye kehlata kehlati kehte kehtay rakhna rakhne
    rakhta banta banti bante raha rahi rahe

    kya kyaa ki ka ke kay ko mein mai mien pe nahi nahin nai nahee na aur ya bhi sirf tak
    tehat taht baad pehle pehlay saath sath khilaf kaise kaisay kese kesay kab kahan kaun kon
    kis kisi kise kitni kitna kitne kyun kyon kyunke kyunki agar jab toh woh wo yeh ye iss
    uss unka unki unke apna apni apne mera meri aap koi kuch sab wala wale walay
    sa baare baray zaroori zaruri mumkin soorat sooraton

    saza sazaa jurm jurmana zamanat mulzim mujrim mujrimana adalat adalatain adalaten qanoon
    qanoonan qanooni qanuni dafa dafaa muqadma muqadmay muqadme dawa dawaa muahida muahide
    muahiday muawza muavza nuqsan nuksan hukm hukam riha rihai giraftar giraftari thana thane
    afsar gawah gawahi jaidad jaedad chori dhoka dehi dhamki wirasat maqtool mutasira fareeq
    miyad samaat dakhil dayar hukoomat hukumat muddai alaih rasi mazeed shakhs raqam ittila
    zabani naqabil qabil andazi takhweef sabit samne samnay mang maang hasil daramad istiqrar
    ijazat darkhwast faisla faislay faisle wakeel wakil
    """.split()
)


def urdu_script_share(text: str) -> float:
    letters = _LETTER.findall(text)
    if not letters:
        return 0.0
    return sum(1 for ch in letters if _ARABIC.match(ch)) / len(letters)


def roman_urdu_hits(text: str) -> tuple[int, int]:
    """(words on the Roman-Urdu list, words), counting Latin-letter words only."""
    words = _WORD.findall(text.lower())
    return sum(w in ROMAN_URDU_WORDS for w in words), len(words)


def detect(text: str) -> Language:
    """The question's language: ``ur`` (Urdu script), ``roman_ur`` or ``en`` (the default)."""
    if urdu_script_share(text) >= URDU_SCRIPT_SHARE:
        return UR
    hits, words = roman_urdu_hits(text)
    if words and hits >= MIN_HITS and hits / words >= MIN_SHARE:
        return ROMAN_UR
    return EN
