> **Status:** Done · **Issue:** [#308](https://github.com/CaseGuard-AI/CaseGuard/issues/308) · **PR:** [#319](https://github.com/CaseGuard-AI/CaseGuard/pull/319)

# #308: the sparse top 20 always reach the reranker (SRA s.42 proviso, dev-062)

## Context
After #303, `dev-062` in English (SRA s.42, the further-relief proviso) still missed its gold section:
- **Dense:** not in the top 50.
- **Sparse:** rank 16.
- **Fused:** not in the top 20, so the cross-encoder never saw it.

In RRF a sparse-only hit scores at most 1/(60 + rank), which is below anything both lists rank. A strong keyword hit can therefore be cut before reranking. The work was tuned on dev only; held-out wasn't read.

## Measuring tool
`pnpm eval:sweep` (`services/ai/src/caseguard_ai/eval/sweep.py`) runs retrieval only on every answerable dev row. For each variant `(fused_k, sparse_floor)` it reports the gold section's rank in the dense list, the sparse list, the candidate list and the full rerank order. Its summary lists the rows each variant loses or gains against the first, and the mean candidate count, which is the reranker's cost. The #303 scratch script is now this committed tool.

## Results (Colab T4, `dumps/2026-11-28-4`, NIM translations, 2026-12-01)
| Variant | en, gold in final 8 (58 rows) | lost | gained | ur | roman_ur | mean candidates |
|---|---|---|---|---|---|---|
| k20 (before) | 55 | – | – | 11/11 | 11/11 | 20 |
| k30 | 55 | dev-014 | dev-009 | 11/11 | 11/11 | 30 |
| k40 | 56 | dev-014 | dev-009, dev-062 | 11/11 | 11/11 | 40 |
| k20 + sparse floor 16 | 56 | – | dev-062 | 11/11 | 11/11 | 25.7 |
| **k20 + sparse floor 20** | **56** | **–** | **dev-062** | **11/11** | **11/11** | **28.9** |

- **A larger `FUSED_K` fails the "no row loses its gold" rule.** dev-014's gold is 2nd after fusion but 7th after reranking at 20 candidates. With 40 candidates the cross-encoder pushes it to 9th.
- **With floor 20, dev-062's gold enters the candidates at 26th, and the cross-encoder ranks it 1st.** dev-014 moves from 7th to 8th, still inside the final list. It is the row to watch.
- **Floor 20 rather than 16:** 16 is exactly dev-062's sparse rank, so it would be tuned to the one failing row. 20 matches `FUSED_K`, which gives the sparse list the same reach as the fused list. The extra cost is about 9 cross-encoder passages per question.

## Change
- `retrieval/hybrid.py`:
  - `SPARSE_FLOOR = 20`.
  - `retrieve(..., sparse_floor=)` appends the sparse top N that aren't already candidates after the fused top `fused_k`, each with its own RRF score.
  - The trace's `fused` list is the full candidate list.
  - Docstring diagram updated.
- `eval/run.py` records `sparse_floor` in a hybrid run's pipeline config.
- `eval/sweep.py` and `pnpm eval:sweep`, documented in `eval/README.md`.
- PRD §8.2 cut-offs row.
- Tests:
  - `test_retrieval.py`: the floor adds the sparse top hits without duplicates, keeps the fused order first, and is on by default.
  - `test_eval_sweep.py`: gold rank, summary, table and CLI.

## Out of scope
- dev-009 is a dense-only hit at rank 15 and misses the fused top 20. Only a larger `FUSED_K` reaches it, and that costs dev-014.
- dev-005 and dev-051/053 are unchanged.
- The held-out recheck (`heldout-031`, #303) belongs to the next measured run.

## Verification
- `services/ai`: the full pytest suite passes locally, including the DB-backed retrieval tests on a throwaway `caseguard_test_308` and the TIFF test now that Pillow is installed (`uv sync --all-extras`). ruff is clean.
- Colab sweeps as in the table above.
