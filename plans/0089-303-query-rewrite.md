> **Status:** Done (dev-verified; held-out recheck pending) · **Issue:** [#303](https://github.com/CaseGuard-AI/CaseGuard/issues/303) · **PR:** [#325](https://github.com/CaseGuard-AI/CaseGuard/pull/325)

# #303: rewrite plain-language questions into statute vocabulary before retrieval

## Context
Plans 0087/0088 showed that #303 is a **plain-language gap**, not a translation bug. When a question uses none of the statute's words, the gold section isn't in the dense or the sparse top 50, in any language:
- dev-072 ("can a court declare I am my father's heir?") and dev-073 (the proviso in plain words) miss in en, ur and roman_ur.
- dev-065, dev-071 (en) and dev-067 (roman_ur) miss for the same reason.
- The retrieval floors can't help, because the gold isn't in either list. Dense floor 30 also cost dev-014.

Held-out stays unread. Everything here is measured on dev.

## Approach: multi-query retrieval with an LLM rewrite
1. **A new prompt, `research/prompts/rewrite_v1.py`.** The input is the English question (the translation, for ur/roman_ur). The output is one line of search terms in the vocabulary Pakistani statutes use, for example "suit for declaration of legal character as heir, Specific Relief Act". Rules:
   - Never answer the question.
   - **Never add a section number** the question didn't contain. A wrong guess pulls in the wrong section, as CPC O.II r.2 did for heldout-031.
   - Keep any act, section or term the question already names.
   - Same versioning rule as translate: change only by adding v2.
2. **`hybrid.retrieve(..., extra_queries=())`.** Each extra query adds a dense list and a sparse list, and RRF fuses all of them (`fuse()` already takes N lists). The sparse/dense floors stay on the original question's lists. The **reranker still scores against the original English question**, so the rewrite can only add candidates, never re-score them. Cost: one more embedding and one more sparse query.
3. **`research/answer.py`.** After `translate`, a `rewrite(gateway, english)` call (temperature 0). An empty or failed rewrite falls back to no extra query, so the answer never fails because of the rewrite. `PipelineConfig.rewrite: bool`, recorded in models/trace: `rewrite_prompt`, `rewrite_model`, `search_query`.
   - **Default off** until the sweep passes, then flipped on in the same PR.
   - B0 is unaffected. B1/B2 get `rewrite` in their recorded config.
4. **Cost:** English questions gain one LLM call (about 4–8 s on NIM). Urdu ones gain a second call after translate. Merging translate and rewrite into one call is a later step, if the latency matters.

## Measurement
- `eval:sweep --rewrite 0,1` (needs `--providers`, also for en) runs both variants on the same rows, and the summary lists the rows lost or gained. `--out` also records `search_query` for **dev** rows, to inspect.
- **Colab:** every answerable dev row in en (70), ur and roman_ur, at k20+s20.
- **Acceptance (#308 bar):**
  - no row loses its gold from the final 8 in any language;
  - gains on dev-065/067/071/072/073;
  - the mean candidate count is reported.
- If the rewrite loses rows, try "rewrite only when the question names no act or section" before giving up.
- Then one B2 `eval:run` on dev, en + ur + roman_ur, to check that answers/citations don't regress. The held-out recheck (#303, #321) waits for the next measured run.

## Result: dev sweep (Colab, 2026-12-05, k20+s20, nvidia-nim rewrites)
| lang | rows | final, rewrite off | final, rewrite on | lost | gained | mean candidates |
|---|---|---|---|---|---|---|
| en | 70 | 63 | **66** | none | dev-009, dev-065, dev-071 | 29.1 → 29.9 |
| ur | 17 | 15 | 15 | none | none | 29.7 → 31.5 |
| roman_ur | 17 | 14 | **15** | none | dev-067 | 30.0 → 31.0 |

- No row lost its gold from the final 8 in any language. Small rerank shifts stay inside 8 (dev-014 8→7, dev-074 4→5, dev-068 5→4).
- **dev-072 and dev-073 still miss in all three languages.** The rewrite doesn't reach a section the question shares no words with, even in statute vocabulary. They stay open under #303.
- **Decision:** the rewrite is on by default (`PipelineConfig.rewrite = True`), so production and B2 change; B0/B1 don't (they aren't hybrid).
- **Cost:** about 2–15 s more per question (one NIM call; median about 4 s).

## Result: dev B2 `eval:run` (Colab, 2026-12-05, nvidia-nim)
| en, 78 rows | rewrite off | rewrite on |
|---|---|---|
| correct | 0.910 | **0.936** |
| citation precision | 0.798 | **0.842** |
| recall / gold-in-context | 0.900 | **0.929** |
| not-supported flagged | 0.949 | 0.949 |
| unanswerable declined | 1.000 | 1.000 |
| unflagged | 10 | 11 |
| p50 / p95 ms | 12,042 / 40,278 | 18,219 / 46,496 |

- No row went from ok to miss. dev-065 and dev-071 went from miss to ok. dev-009 now retrieves its gold section, but the model still doesn't cite it. dev-072 and dev-073 still miss.
- **ur** (rewrite on only): 0.824 correct (14/17), precision 0.553, gold-in-context 0.875. The misses are dev-072 and dev-073, plus an ERR on dev-026: the generation token budget ran out, which isn't the rewrite. No ur run with the rewrite off was made in this session; the retrieval sweep above shows no ur losses.
- **roman_ur** (rewrite on only): 0.824 correct (14/17), precision 0.633, not-supported flagged 0.882, gold-in-context 0.824, p50 32 s. The misses are dev-072 and dev-073, plus **dev-062**: its gold section was retrieved at rank 1 in the sweep, but the model cited nothing. That's a generation-side miss to recheck, because the sweep showed dev-062 roman_ur unchanged by the rewrite. dev-067, the #303 repro row, is now ok.
- **Latency:** the p50 rises by about 6 s. Merging translate and rewrite into one call is the follow-up if that matters.
- The held-out recheck (#303 heldout-031, #321 heldout-005) happens in the next measured run.

## Files
- New: `services/ai/src/caseguard_ai/research/prompts/rewrite_v1.py`
- `retrieval/hybrid.py` (`extra_queries`), `research/answer.py` (`rewrite`, `PipelineConfig.rewrite`), `eval/sweep.py` (`--rewrite`), `eval/run.py` (records it)
- Tests:
  - `test_retrieval.py`: extra queries add candidates, keep the floors, rerank against the original question.
  - New `test_rewrite_prompt.py`: parse, empty reply → no query.
  - `test_eval_sweep.py`: CLI and variant name.
  - `test_answer*.py`: a failed rewrite falls back, and the trace fields are recorded.
- Docs: `eval/README.md`, the `hybrid.py` docstring, the PRD §8.2 retrieval row, the CHANGELOG and work log in the follow-up docs PR.

## Verification
- Locally: ruff, mypy and pytest (DB tests in CI). Before merging, the Colab sweep and the dev `eval:run` results go into this plan.
