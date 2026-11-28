# Evaluation (PRD §11)

- `testset/` holds the 60 dev and 40 held-out questions. See [testset/README.md](testset/README.md).
- `runs/` holds the run files `pnpm eval:run` writes. It is git-ignored.

## Running the baselines (#276)

```powershell
pnpm data:pull -- --dump eval-frozen-2          # the corpus the test set is pinned to
pnpm eval:run -- --baseline B2 --limit 3        # a smoke run on the first 3 dev questions
pnpm eval:run -- --baseline all --providers nvidia-nim
pnpm eval:run -- --baseline B2 --heldout        # the frozen held-out set: measured runs only
pnpm eval:run -- compare                        # a table over every file in eval/runs/
pnpm eval:run -- compare eval/runs/a.json eval/runs/b.json
```

| Baseline | Pipeline |
|---|---|
| B0 | The LLM alone. No passages, prompt `answer-b0-v1`. Citations are read from the prose ("section 302 of the Pakistan Penal Code"). |
| B1 | Dense retrieval only: no sparse search, no RRF, no rerank. Then the trust layer. |
| B2 | Hybrid + RRF + rerank, the production pipeline. Then the trust layer. |

"Full" (B2 + graph) comes once graph expansion is wired into research. RAGAS isn't run yet, so `ragas` is `null` in every run file.

Dev is the default. `--heldout` is for measured runs only, and the runner refuses it if `heldout.jsonl` no longer matches `FROZEN.sha256`. `--providers` is the allow-list, as the api sends it (default: local providers only, SEC-11). `--corpus-label` records which snapshot you restored (default `eval-frozen-2`). The run file also records the live `corpus_meta` row, the document and chunk counts, and the Alembic revision. If those don't match the label's pin (`eval-frozen-2` means chunker version 2 at AI migration `0003`), the runner warns and writes the differences to `corpus.label_mismatch`. A run with a mismatch isn't a measured run.

Eval runs **write nothing to the database**. Each question goes through the same retrieve, generate and verify steps as `answer_question`, but the trace isn't stored, so `ai.answer_traces` keeps only real answers. The run file holds what a trace would.

## Metrics

A citation is correct when its source is a gold act (the title starts with the act's name in `ACTS`) and its chunk `section_id` is the gold section. Dashes and case are ignored, so `22-A` matches `22A`.

| Metric | Definition |
|---|---|
| `citation_correctness` | Share of questions answered right. An answerable question is right when the answer cites a gold section. An unanswerable one is right when the system says "not supported". A question that errored counts as wrong. |
| `citation_precision` | Share of all citations that are gold |
| `gold_recall` | On answerable questions, the mean share of gold sections cited |
| `not_supported_accuracy` | Share of questions where the system answered exactly when the question is answerable |
| `unanswerable_declined` / `answerable_declined` | The decline rate on each kind of question |
| `unflagged_incorrect` | Citations that miss the gold, including any citation on an unanswerable question, yet came out `verified`. B0 has no trust layer, so all its incorrect citations count. A non-gold citation can still be fair, so this is an upper bound. |
| `gold_in_passages` | On answerable questions, the share where a gold section was among the passages the model saw |
| `latency_ms` | Mean, p50, p95 and max per question, for retrieval, generation and checks together |

Each run file records the baseline and its retrieval settings, every model id and revision with its parameters, the prompt versions, `VERIFIER_VERSION`, the corpus, the git commit (and whether the tree was dirty), and the test set file's sha256 (FR-EVAL-4). It also holds every question's citations and statuses.
