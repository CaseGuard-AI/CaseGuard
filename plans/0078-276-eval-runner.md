> **Status:** Done · **Issue:** [#276](https://github.com/CaseGuard-AI/CaseGuard/issues/276) · **PR:** [#279](https://github.com/CaseGuard-AI/CaseGuard/pull/279)

# #276: the deterministic eval runner (B0/B1/B2)

## Context
PRD §11 defines the baselines (B0 LLM only, B1 dense only, B2 hybrid + RRF + rerank, Full) and the metrics. FR-EVAL-4 wants runs stored with their full configuration so they can be compared, and FR-EVAL-6 makes citation correctness a formal metric. The frozen test set (#22) is in `eval/testset/`. Nothing ran it yet.

## Change
- **Pipeline switches.** `retrieve(..., mode="hybrid"|"dense", rerank=True)` in `retrieval/hybrid.py`. `mode="dense"` runs no sparse search and no fusion. `rerank=False` keeps the ranked order and skips the cross-encoder. `research/answer.py` adds `PipelineConfig(retrieval="none"|"dense"|"hybrid", rerank=True)` and `DEFAULT_PIPELINE`, and splits `generate()` (retrieve, prompt, parse; reads only) out of `answer_question()`. Both take `config=DEFAULT_PIPELINE`. With the defaults, behaviour and the stored trace are unchanged: the `pipeline` key in `models` only appears for a non-default config.
- **B0 prompt.** `research/prompts/answer_b0_v1.py` (`answer-b0-v1`): no passages, and the model names the act and section in prose.
- **Runner.** `eval/run.py` (`pnpm eval:run`). It reads dev by default and the held-out set only with `--heldout` (refused if it no longer matches `FROZEN.sha256`). Options: `--baseline B0|B1|B2|all`, `--limit`, `--providers`, `--corpus-label` (default `eval-frozen-2`). It writes `eval/runs/<UTC>-<baseline>.json`. `compare` prints a table across run files.
- **Metrics** (deterministic, per question and aggregate). A citation is matched to the gold `{act, section}` through the source title (`ACTS` prefixes) and the chunk `section_id`. B0 instead gets its citations parsed from the prose (`mentioned_sections`).
  - citation correctness: an answerable row cites a gold section, and an unanswerable row says "not supported".
  - citation precision and gold recall.
  - "not supported" accuracy, plus the decline rates on unanswerable and answerable rows.
  - unflagged incorrect citations: citations off the gold that came out `verified` (all of B0's).
  - gold section among the passages.
  - latency: mean, p50, p95 and max.
- **Recorded per run** (FR-EVAL-4): the generation, judge, embedding, reranker and support model ids and revisions, temperature, max_tokens, thresholds, the prompt versions, `VERIFIER_VERSION`, retrieval k's, the corpus label plus the live `corpus_meta`, counts and Alembic revision, the git commit and dirty flag, and the test-set file's sha256 with a frozen match. `ragas: null`.
- **No traces are written.** The runner calls `generate` and `verify_markers` on a read-only connection rather than `answer_question`, so an eval sweep doesn't fill `ai.answer_traces`. The run file keeps the trace's shape (list sizes, models, statuses).
- `eval/runs/` is git-ignored. Usage is in `eval/README.md`.
- **Review fixes (PR #279):**
  - The corpus pin is chunker version plus document and chunk counts. The schema head isn't compared, because 0004 is on staging.
  - `--heldout` is refused without `FROZEN.sha256`.
  - An unreadable corpus is recorded as a `label_mismatch`.
  - B0 prose lists (`302/34`, `34 and 302`, `read with`) give one citation per number.
  - FAIL messages go to stderr and list run files already written.
  - `--limit` must be at least 1.
  - Run files are named to the microsecond, opened exclusively, and given a `-N` suffix on a clash.
  - `compare` reports a missing file without a traceback.

## Tests
`services/ai/tests/test_eval_run.py`:
- section and act matching, and prose citation parsing.
- each metric, including errors counting as wrong.
- B1 calls no sparse search and no reranker. The default calls both.
- B0 sends no passages and never touches the database.
- B1 and B2 reach `retrieve` with the right switches, and production `models` keep their shape.
- the run file shape, the file name, the compare table and the CLI defaults.
- end to end on a tiny corpus (B1 and B2, with `AI_TEST_DATABASE_URL`): s. 302 is scored correct and no `ai.answer_traces` or `ai.citations` rows are written.

## Out of scope
RAGAS (FR-EVAL-1), the Full baseline (graph expansion isn't in research yet), the guardrail suite (FR-EVAL-2), the 20% judge spot check, and Urdu phrasings as extra questions.

## Verification
`uv run pytest`, `ruff check`, `ruff format --check` and mypy in services/ai. Optionally `pnpm eval:run -- --baseline B2 --limit 3` against the restored `eval-frozen-2` corpus.
