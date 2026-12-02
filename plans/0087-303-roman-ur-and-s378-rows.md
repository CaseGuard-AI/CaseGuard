> **Status:** In progress · **Issue:** [#303](https://github.com/CaseGuard-AI/CaseGuard/issues/303) (+ heldout-005 issue, to be opened) · **PR:** –

# #303 roman_ur SRA s.42 and the PPC s.378 English miss: dev repro rows

## Context
The measured held-out run on staging `1225b04` (#303, comment 7324418556) left two misses:
- `heldout-031` (SRA s.42) in **roman_ur**: it cites CPC O.II r.2, and the gold isn't in context. en and ur are fixed.
- `heldout-005` (PPC s.378, theft) in **en**: it cites nothing. This is the only en miss out of 40.

Held-out phrasings are never read or tuned on. Both misses are reproduced on new dev rows.

## Rows
- **dev-065..067 (civil, SRA s.42)** have en, ur and roman_ur phrasings. The Roman Urdu uses terms dev-061/062 don't: *istiqrari dawa*, *dawa-e-istiqrar*, *izhar-e-haq*, *haq-e-milkiyat*, "declaration ka suit", "title", *daad rasi* / *dadrasi*. dev-067 is the proviso (further relief).
- **dev-068..070 (criminal, PPC s.378)**, English only. These are definition questions (intention, movable property, possession, consent, moving it), as against dev-008 (s.379, punishment).
- dev now has 70 rows, 35 civil and 35 criminal. My first dev-068 wording matched a held-out question word for word, and `eval:testset check` flagged it, so I reworded it.

## Next
1. Colab: `eval:sweep --ids dev-008,dev-061,dev-062,dev-065..070`, then ur and roman_ur on the s.42 rows with `--out`, to read `question_en`.
2. Fix where the sweep shows the cause: a translate-v2 glossary entry, or a retrieval change in `hybrid.py`. Measure on all answerable dev rows with no rows lost.
3. Docs PR: work log, CHANGELOG, status Done.

## Verification
- `pnpm eval:testset check` is ok, and `tests/test_eval_testset.py` passes.
- Colab sweep results are to be added here.
