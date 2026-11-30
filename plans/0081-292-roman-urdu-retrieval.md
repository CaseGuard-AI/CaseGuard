> **Status:** Done · **Issue:** [#292](https://github.com/CaseGuard-AI/CaseGuard/issues/292) · **PR:** [#302](https://github.com/CaseGuard-AI/CaseGuard/pull/302)

# #292: Roman-Urdu questions reach the gold section

## Context
In the first FR-LANG-1 run (2026-11-29, B2, 3 rows), Urdu script matched English 3/3 but Roman Urdu matched only 1/3. On `dev-008` and `dev-017` the gold section never reached the context. The issue gave two suspects:
- (a) the `translate-v1` translation;
- (b) the dense search embedding the Roman-Urdu original, which bge-m3 handles poorly.

## Diagnosis (Colab T4, `dumps/2026-11-28-4`, NIM, 2026-11-30)
A scratch script translated each of the 7 dev rows that have phrasings, then ranked the gold section three ways:
- the current split (sparse and reranker read the English, dense embeds the original);
- dense embedding the English;
- the gold English question, as a reference.

| Phrasing | Translation | Gold in dense top 50, original embedded | Gold in final passages, original embedded | Gold in final passages, English embedded |
|---|---|---|---|---|
| Roman Urdu | correct on 7/7 | **0/7** | 3/7 (via sparse only) | **7/7** (rank 1–2) |
| Urdu script | correct on 7/7 | 7/7 (rank 1–2) | 7/7 | 7/7 |

So the cause is (b) alone. The translations are right, and `translate-v2` isn't needed. bge-m3 ranks Urdu script as well as English but never finds the gold section from Roman Urdu.

## Change
- `research/answer.py`: pass `dense_question` (the original) only when the question is Urdu script. A Roman-Urdu question is searched in English throughout.
- The test in `tests/test_urdu.py` changes: Roman Urdu now has no `dense_question`. A new test checks that Urdu script keeps its original.
- Updated the texts that describe the flow: the `answer.py` and `retrieval/hybrid.py` docstrings, `eval/README.md`, and PRD §8.3 step 3.

## Out of scope
- The `llm_budget_exhausted` retries on first generation calls (seen again on the judge role). The retry with double the budget answers, so they are noise rather than a failure.
- #293, the full measured run including `--heldout`.

## Verification
- Locally: the full `services/ai` suite gives 504 passed and 244 skipped (the DB tests, with no local Postgres). The known Pillow TIFF test is deselected. `ruff` is clean.
- On Colab (T4, `17b866b`, `dumps/2026-11-28-4`, NIM `nemotron-3.5-super-vl-120b-a12b`, 2026-11-30): B2 on the 7 dev rows with phrasings.

| Run | correct | gold-in-ctx | precision | compare-lang vs en |
|---|---|---|---|---|
| en | 7/7 | 1.000 | 0.579 | - |
| ur | 6/7 | 1.000 | 0.688 | matched 5/6 |
| roman_ur | **7/7** (was 1/3) | **1.000** (was 1/3) | 0.636 | **matched 5/7** (was 1/3) |

  - The ur error on `dev-026` is a NIM flake ("empty answer (the model used its whole budget reasoning)"), and the ur path didn't change.
  - Both roman_ur "differs" rows cite the gold section and differ only in extra side citations:
    - `dev-040`: en also cites CA s.53 and SRA s.19, and ur differs the same way;
    - `dev-049`: roman_ur adds LA s.4.
  - Roman Urdu is now at the Urdu-script level, which was the issue's done-when.
