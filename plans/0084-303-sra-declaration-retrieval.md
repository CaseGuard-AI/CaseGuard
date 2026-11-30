> **Status:** Done · **Issue:** [#303](https://github.com/CaseGuard-AI/CaseGuard/issues/303) · **PR:** [#307](https://github.com/CaseGuard-AI/CaseGuard/pull/307)

# #303: Urdu and Roman-Urdu questions on SRA s.42 reach the gold section

## Context
In the measured FR-LANG-1 run for #293, `heldout-031` (gold SRA s.42) got the gold section into the context in English but not in ur or roman_ur, though its translations looked right. The held-out row is frozen, so its phrasings were not read or used here. The work reproduces the miss on new dev rows, diagnoses and fixes it there, and leaves the held-out recheck to a later measured run.

## Repro rows
- `dev-061` and `dev-062`: SRA s.42, the declaration of a right to property and the further-relief proviso. Each has en, ur and roman_ur phrasings written from the statute text (`needs_native_review: true`).
- `dev-063` and `dev-064` (PPC s.411 and s.447) keep the split half civil and half criminal.
- `eval:testset check` now requires dev to have at least 60 rows, so dev can grow when a bug needs repro rows. The held-out split stays at exactly 40 and is still frozen.

## Diagnosis (Colab T4, `dumps/2026-11-28-4`, NIM, 2026-12-01)
A scratch script ranked the gold chunk in the dense, sparse, fused, reranked and final lists for each new row and language. It found three causes, none of them in the Urdu-only code.

1. **The sparse search never found SRA s.42, in any language, English included.** `ts_rank_cd` without normalisation lets long judgments that repeat "court", "plaintiff" and "declaration" fill the sparse top 50, so the short statute section could only come in through dense search. A retrieval-only sweep over the 58 answerable dev rows in English found:

   | `ts_rank_cd` normalisation | Gold in sparse top 50 | Gold in final 8 |
   |---|---|---|
   | 0 (before) | 43/58 | 54/58 |
   | **1** (÷ 1 + log length) | **53/58** | 54/58 |
   | 2 (÷ length) | 50/58 | 54/58 (dev-014 lost, dev-043 gained) |
   | 32 | 43/58 | 54/58 |

   With normalisation 1, no row lost its gold section from the final list.

2. **`translate-v1` got legal terms wrong.** It translated Roman-Urdu *dad rasi* (relief) as "evidence", so dev-062 roman_ur missed. It translated Urdu-script *mudakhlat-e-beja* (trespass) as "interference without justification", so dev-064 ur missed.

3. **Embedding the Urdu-script original never helped.** On the four new rows, dense search on the original ranked gold no better than on the English translation, and on dev-064 it missed s.447 while the English ranked it first. In #292's 7 rows, the two were equal (7/7).

## Change
- `retrieval/hybrid.py`: `ts_rank_cd(..., 1)` in both the corpus and case branches (`SPARSE_RANK_NORMALISATION`).
- `research/prompts/translate_v2.py`: the v1 rules plus a glossary of common legal terms in Urdu script and Roman Urdu. It's general vocabulary, not taken from held-out questions. `answer.py` and the eval runner record `translate-v2`.
- `research/answer.py` and `retrieval/hybrid.py`: every search reads the English translation. `retrieve()` drops `dense_question`.
- Tests in `test_retrieval.py`, `test_urdu.py` and `test_eval_testset.py`. The texts updated are PRD §8.3 step 3, `eval/README.md` and the docstrings.

## Out of scope
- **dev-062 in English still misses (#308).** Dense search doesn't rank the proviso, and sparse ranks it 16th, which isn't enough to get it into the fused top 20. This is an English retrieval limit, not a language gap. Possible follow-ups: a larger `FUSED_K`, or a dense query expanded with the statute's wording.
- The held-out recheck (`heldout-031`) belongs to the next measured FR-LANG-1 run.

## Verification
- Locally, the `services/ai` suite passes, except the Pillow TIFF test, which is deselected. ruff is clean. CI runs the DB-backed retrieval tests.
- **Colab B2** on the 11 dev rows with phrasings (T4, commit `93030ba`, `dumps/2026-11-28-4`, NIM `nemotron-3.5-super-vl-120b-a12b`, 2026-12-01):

| Run | correct | gold-in-ctx | precision | compare-lang vs en |
|---|---|---|---|---|
| en | 10/11 | 0.909 | 0.750 | - |
| ur | 10/11 | **1.000** | 0.778 | matched 7/10 |
| roman_ur | **11/11** | **1.000** | 0.667 | matched 7/11 |

  - All three SRA s.42 cases in the new rows reach the context and get cited in both ur and roman_ur. Before the fix, dev-062 roman_ur and dev-064 ur missed.
  - The ur error on `dev-040` is a NIM flake (`llm_budget_exhausted`, empty answer). It isn't a retrieval miss.
  - The "differs" rows cite the gold section and differ only in side citations (dev-017 adds PPC s.507, dev-019 adds QSO s.39, and dev-040 roman_ur drops CA s.53), or English misses (dev-062).
  - Against plan 0081's run on the first 7 rows, roman_ur stays at 7/7 and ur goes from 6/7 to 6/7 plus one flake. Nothing regressed.
