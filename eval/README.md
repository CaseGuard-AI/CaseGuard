# Evaluation (PRD §11)

- `testset/` holds the dev (64) and held-out (40) questions. See [testset/README.md](testset/README.md).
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

Dev is the default. `--heldout` is for measured runs only. The runner refuses it if `FROZEN.sha256` is missing or `heldout.jsonl` no longer matches it. Run files are named `<UTC start, to the microsecond>Z-<baseline>.json` and are never overwritten: a clash gets `-2`. If one baseline of `--baseline all` fails, the runner says on stderr which run files the earlier baselines already wrote. `--providers` is the allow-list, as the api sends it (default: local providers only, SEC-11). `--corpus-label` records which snapshot you restored (default `eval-frozen-2`). The run file also records the live `corpus_meta` row, the document and chunk counts, and the Alembic revision. The pin checks only properties of the corpus itself. `eval-frozen-2` means chunker version 2, 56,658 documents and 60,769 chunks. The Alembic revision is recorded but not compared, because later migrations don't change the corpus. If the corpus doesn't match its pin, or can't be read at all, the runner warns and writes the reason to `corpus.label_mismatch`. A run with a mismatch isn't a measured run.

Eval runs **write nothing to the database**. Each question goes through the same retrieve, generate and verify steps as `answer_question`, but the trace isn't stored, so `ai.answer_traces` keeps only real answers. The run file holds what a trace would.

## Urdu and Roman Urdu (FR-LANG-1, #281)

```powershell
pnpm eval:run -- --baseline B2                          # the English run
pnpm eval:run -- --baseline B2 --language ur            # the same rows' Urdu phrasings
pnpm eval:run -- --baseline B2 --language roman_ur      # ... and their Roman-Urdu phrasings
pnpm eval:run -- compare-lang eval/runs/<english>.json eval/runs/<...>-B2-ur.json
```

To compare a few rows without running the whole English set, pick them by id: `--ids dev-008,dev-017,dev-019` (applied before `--language` and `--limit`; an unknown id is refused). The run file records them under `testset.ids`.

`--language ur` or `--language roman_ur` runs only the rows that have that phrasing (the `urdu` / `roman_urdu` fields, 19 rows across both splits today), asked in that language. The question goes through the PRD §8.3 flow: it's translated to English (prompt `translate-v2`, #303), every search reads the English (bge-m3 misses on Roman Urdu, #292, and sometimes on Urdu script, #303), and the answer uses `answer-v2`, whose English claims the trust layer checks. The run file is named `...-<baseline>-<language>.json`. It records `config.language` and the `translate` prompt, and each question keeps its English `translation`. `--limit` counts the rows that have the phrasing. A B0 language run isn't translated (B0 retrieves nothing), and its prose citations are only read from English patterns, so use B1 or B2 for FR-LANG-1.

`compare-lang <english run> <urdu run>` is the FR-LANG-1 check. For each question of the Urdu run it prints `match` when the cited `{act, section}` set is the same as in the English run, `differs` when it isn't, `error` when either run errored on that row, and `not in the English run` when the row is missing. The last line is `matched M/N`. Notes flag runs that differ in baseline, commit or corpus, or a first run that isn't English. Both runs should use the same baseline, commit and corpus.

## Retrieval sweep (#308)

`pnpm eval:sweep` runs retrieval only, generating no answer, on every answerable dev row. For each row it prints where the gold section ranks in the dense and sparse lists, among the reranker's candidates, and after reranking. A rank of 8 or better is in the final list. It never reads the held-out split.

```bash
pnpm eval:sweep -- --fused-k 20,40 --sparse-floor 0,20   # compare variants; the summary lists rows lost or gained
pnpm eval:sweep -- --dense-floor 0,30                    # dense top N always reranked (off by default, #303)
pnpm eval:sweep -- --rewrite 0,1 --providers nvidia-nim  # also search the statute-vocabulary rewrite (#303)
pnpm eval:run -- --rewrite on --providers nvidia-nim     # B2 with the rewrite, before it is the default
pnpm eval:sweep -- --ids dev-062
pnpm eval:sweep -- --language ur --providers nvidia-nim  # translated first, as research does
```

Each variant's summary line also gives the mean candidate count, which is the reranker's cost. The models need a GPU or about 5 GB of free RAM; on a small laptop, run it in the Colab notebook after steps 1–6.

## Metrics

A citation is correct when its source is a gold act (the title starts with the act's name in `ACTS`) and its chunk `section_id` is the gold section. Dashes and case are ignored, so `22-A` matches `22A`. B0's prose lists count once per number: "sections 302/34 PPC", "section 34 and 302 of the PPC" and "s. 302 read with s. 34" each give two citations.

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
