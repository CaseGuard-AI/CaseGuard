> **Status:** Done · **Issue:** [#303](https://github.com/CaseGuard-AI/CaseGuard/issues/303), [#321](https://github.com/CaseGuard-AI/CaseGuard/issues/321) · **PR:** [#322](https://github.com/CaseGuard-AI/CaseGuard/pull/322)

# #303 / #321: dev repro rows and a measured dense floor (no default change)

## Context
The measured held-out run on staging `1225b04` (#303, comment 7324418556) left two misses:
- `heldout-031` (SRA s.42) in **roman_ur**: it cites CPC O.II r.2, and the gold isn't in context. en and ur are fixed.
- `heldout-005` (PPC s.378, theft) in **en**: it cites nothing (#321). This is the only en miss out of 40.

Held-out phrasings are never read or tuned on. Both misses get new dev rows.

## Rows
- **dev-065..067 (civil, SRA s.42)** have en, ur and roman_ur phrasings. The Roman Urdu uses terms dev-061/062 don't: *istiqrari dawa*, *dawa-e-istiqrar*, *izhar-e-haq*, *haq-e-milkiyat*, "declaration ka suit", "title", *daad rasi* / *dadrasi*. dev-067 is the proviso (further relief).
- **dev-068..070 (criminal, PPC s.378)**, English only. These are definition questions, as against dev-008 (s.379, punishment).
- dev now has 70 rows, 35 civil and 35 criminal. `eval:testset check` flagged my first dev-068 wording as a word-for-word duplicate of a held-out question, so I reworded it.

## Findings (Colab, `dumps/2026-11-28-4`, NIM translations, 2026-12-02)
- **The #303 roman_ur miss reproduces on dev-067.** The translation is faithful ("…is a suit for declaration alone sufficient, or is it necessary to claim relief?"). The Roman Urdu has no word for "title" or "plaintiff", so dense ranks the gold 28th and sparse doesn't find it. A glossary entry can't fix this.
- **#321 does not reproduce.** dev-068..070 rerank s.378 5th, 1st and 1st.
- **dev-065 en is a new miss.** Dense doesn't find it, and sparse ranks it 26th, beyond the floor of 20.

### Floor sweep (`--sparse-floor 20,30 --dense-floor 0,20,30`)
| Variant | en final (64) | lost | gained | ur (14) | roman_ur (14) | mean candidates (en) |
|---|---|---|---|---|---|---|
| **k20+s20 (current)** | **61** | – | – | 14 | 13 | 28.9 |
| k20+s20+d20 | 61 | dev-014 | dev-009 | 14 | 13 | 36.9 |
| k20+s20+d30 | 61 | dev-014 | dev-009 | 14 | 14 (+dev-067) | 45.1 |
| k20+s30 | 62 | – | dev-065 | 14 | 13 | 37.1 |
| k20+s30+d20 | 62 | dev-014 | dev-009, dev-065 | 14 | 13 | 45.1 |
| k20+s30+d30 | 62 | dev-014 | dev-009, dev-065 | 14 | 14 (+dev-067) | 53.2 |

## Decision (the user, 2026-12-02): keep the defaults
- **No dense floor.** Every dense floor pushes dev-014's gold from 8th to 9th, the same effect as `FUSED_K` 40 in #308. That fails the no-loss rule.
- **Sparse floor stays 20.** 30 gains only dev-065, whose sparse rank is 26, so it would be tuned to one row, and it costs about 8 more cross-encoder passages per question (+28%).
- **What ships:** the dev rows, plus `dense_floor` / `--dense-floor` as measuring machinery, off by default (`DENSE_FLOOR = 0`).

## Open
- #303 roman_ur (dev-067 and heldout-031): a vague query that only dense finds, and too low. Next ideas: rerank depth vs `FINAL_K` (dev-014 is the limit), or query expansion.
- #321: write harder dev rows, such as scenario wording, to reproduce it.
- dev-065 en: known miss.

## Verification
- `pnpm eval:testset check` is ok. ruff and mypy are clean on the changed files. `test_eval_sweep.py` and `test_eval_testset.py` pass locally, and CI runs the DB-backed `test_retrieval.py`.
- Colab sweeps as in the table above.
