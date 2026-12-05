# Session handoff: continue from here

*Updated 2026-12-06, at the end of the lead developer's last session.* This file says **what to do next and exactly how**. What has already been done is in [`work-log.md`](work-log.md) (one heading per piece of work) and [`CHANGELOG.md`](../../CHANGELOG.md).

**Using an AI coding assistant** (Claude Code, Copilot, Antigravity, Cursor, …)? Tell it: *"Read `AGENTS.md` and `docs/engineering/session-handoff.md`, then do task T1."* Each task below is self-contained: what to run, which files to touch, and how to know it's done. Give the assistant **one task at a time**.

## 0. State on 2026-12-06

- **`staging`** is the integration branch, and every PR targets it.
  - **`main`** is 167 commits behind and was last released 2026-10-23. Task T7 covers the release.
- **Built and working:**
  - collector;
  - Express API with auth;
  - Next.js web app;
  - FastAPI AI service:
    - hybrid retrieval: dense + sparse + RRF + rerank, plus the new query rewrite;
    - trust layer: existence and support checks;
    - Urdu and Roman-Urdu Q&A;
    - temporal machinery;
    - document ingestion;
  - eval runner for the B0/B1/B2 baselines;
  - Windows one-click launcher (`start.bat` / `stop.bat`).
- **Not built:** these are the PRD milestone gaps.
  - **GraphRAG in answers** and the **Full** eval baseline (M2).
  - **RAGAS** metrics (M2).
  - A **deployed demo** (M3).
  - Real **curated amendment histories**, which only people can supply (#314).
- **Last measured quality** (dev set, B2, English, 78 questions, 2026-12-05):
  - correct 0.936;
  - citation precision 0.842;
  - recall 0.929;
  - p50 latency 18 s on NVIDIA NIM.
  - Urdu and Roman Urdu: 0.824 correct each (17 questions).

### Open PR

| PR | What | Action |
|---|---|---|
| **#325** | Statute-vocabulary query rewrite, on by default (#303, plan 0089). The dev sweep and B2 runs are recorded in [`plans/0089-303-query-rewrite.md`](../../plans/0089-303-query-rewrite.md) | **T0: merge it** once CI is green |

### Open issues

| Issue | What | Who |
|---|---|---|
| #303 | Plain-language SRA s.42 questions miss the gold section. dev-072/073 still miss in every language; held-out recheck pending | Code: T1, T2 |
| #321 | heldout-005 (PPC s.378, en) cited nothing. Not reproduced on dev | Code: T1 |
| #295 | The area classifier leaves 98.8% of judgments unclassified | Waits on #311, then T6 |
| #311 | Label the 200-judgment area sample (`eval/area-review/sample-v1.csv`) | **People** |
| #312 | Native-speaker review of the app's Urdu strings (`docs/engineering/urdu-review/ur-review.csv`) | **People** |
| #313 | Native-speaker check of the Urdu/Roman-Urdu eval questions (verdicts in a comment; never edit held-out) | **People** |
| #314 | Curate real amendment histories plus at least 8 as-of eval questions (`docs/engineering/temporal-worksheet.md`) | **People** |
| #315 | A letter to the Supreme Court asking for access (the probe got HTTP 403) | **People** |

**Security:** Dependabot alert #125 (critical) is on `cross-spawn` in `pnpm-lock.yaml`. The fix is 7.1.0 or later. See T8.

## 1. Before any task (once per machine)

1. `git switch staging` then `git pull`.
2. Follow [`GUIDE.md`](../../GUIDE.md) §3 to set up: Docker Desktop, `pnpm install`, `uv sync --all-extras --dev` in `services/ai` and `services/collector`, and `.env` copied from `.env.example`.
3. Restore the corpus: see "Downloading the database" below.
4. **Low RAM (8 GB)?** The AI models need about 5 GB. Run the AI service and all evals on Colab: [`notebooks/colab-ai-service.ipynb`](../../notebooks/colab-ai-service.ipynb), and see "Colab recipes" below.

## 2. Task cards (do them in order)

Every code task follows the workflow in `AGENTS.md`:
- a branch off `staging`;
- a plan in `plans/NNNN-…`;
- tests;
- a PR to `staging`;
- CI green, then merge.

### T0. Merge PR #325 (query rewrite)
- **Do:** check `gh pr checks 325`. When every check passes, merge it (squash, keep the branch).
- **If CI fails:** run the failing test locally with a test database (see "Running the DB tests locally" in the gotchas). The usual cause is a fake gateway that doesn't expect the rewrite call. See `FakeGateway` in `services/ai/tests/test_answer.py`.
- **Done when:** #325 is merged. Plan 0089's PR link is already filled in.

### T1. Measured held-out run (closes or updates #303 and #321)
- **Why:** the rewrite was tuned on dev only. The held-out set has to confirm it. Held-out is run **only** for measured runs, never to tune.
- **Do (Colab):** run notebook steps 1–6 on `BRANCH = "staging"` (after T0). Then use the "held-out run" recipe below, which runs en, ur and roman_ur and **downloads the run files**. The last held-out per-row JSON was lost because nobody downloaded it.
- **Then:**
  1. Post a comment on #303 with the summary lines, and say whether `heldout-031` hit in ur and roman_ur.
  2. Post on #321 whether `heldout-005` hit in en.
  3. Close each issue whose row now hits.
  4. Add a work-log heading with the table.
- **Done when:** both issues have the measured result, and the run files are saved (attach them to the issue or keep them in the team drive).

### T2. dev-072 / dev-073 still miss (#303 residual) — investigation
- **What:** both ask about SRA s.42 (a declaration of legal status) in everyday words. dev-072: "can a court declare I am my father's heir?"; dev-073 is the proviso. Neither the dense nor the sparse list ranks s.42 in its top 50, even with the rewrite.
- **Do:**
  1. On Colab: `!uv run --no-sync python -m caseguard_ai.eval.sweep --ids dev-072,dev-073 --rewrite 1 --providers nvidia-nim --out /content/sweep-072.json`. Read `search_query` in the output: did the rewrite produce statute words ("declaration", "legal character", "Specific Relief Act")?
  2. If the rewrite is poor, write `rewrite_v2.py`, a **new file**. Never edit `rewrite_v1.py`, because prompts are versioned. Add one or two worked examples, then sweep **all** dev rows with `--rewrite 0,1` and accept only if no row is lost.
  3. If the rewrite is good but s.42 still isn't retrieved, it's a retrieval-depth issue. Try `--fused-k 30` or `--sparse-floor 30` sweeps. Earlier, FUSED_K 40 and dense floors cost dev-014, so check that row.
- **Rules:** tune on dev only. Never read or copy held-out questions. Run `pnpm eval:testset -- check` before committing new dev rows.
- **Done when:** a PR either improves dev-072/073 with no lost rows, or records in the plan and on #303 why it can't be done cheaply.

### T3. Gold retrieved but not cited (generation-side misses)
- **What:** dev-009 (en) and dev-062 (roman_ur) now have their gold section in the context, but the model cites nothing or the wrong section. The ur run also hit an ERR on dev-026 when the model ran out of tokens (`llm_budget_exhausted`).
- **Do:** run `pnpm research:ask -- "<the dev question>" --providers nvidia-nim` (in Colab: `!uv run --no-sync python -m caseguard_ai.research.ask_cli -- "<question>" --providers nvidia-nim`). Read the raw reply and the numbered passages. Decide whether it's the prompt (`research/prompts/answer_v1.py` / `answer_v2.py`; any change is a new version file) or the token budget (`max_tokens` in `research/answer.py`).
- **Done when:** a measured dev B2 run shows the rows fixed and no other row lost.

### T4. Latency: one call for translate + rewrite (optional)
- **What:** an Urdu question now makes 3 LLM calls (translate, rewrite, answer), and p50 went up about 6 s.
- **Do:** add a new prompt (e.g. `translate_rewrite_v1.py`) that returns both the English and the search terms. Then use it in `research/answer.py` where `translate()` and `rewrite()` are called back to back. Record both in the trace as today.
- **Done when:** a dev run shows the same quality with lower p50.

### T5. M2 gap: GraphRAG in answers plus the "Full" baseline, then RAGAS
- **GraphRAG:** PRD §9.3 and FR-RES-3. The graph tables and builder exist (`pnpm ai:graph-build`; `services/ai/src/caseguard_ai/graph/build.py` builds the edges and `graph/traverse.py` walks them; precedent search already uses them), but answers don't use them yet.
  - Add an optional step after retrieval: expand the candidates through the citation and amendment edges.
  - Put it behind a `PipelineConfig.graph` flag and add a `"Full"` entry to `BASELINES` in `services/ai/src/caseguard_ai/eval/run.py`.
- **RAGAS:** FR-EVAL-1. Add RAGAS context precision/recall, faithfulness and answer relevance to the eval runner's metrics. The judge model must be recorded in the run file.
- **Done when:** `pnpm eval:run -- --baseline all` reports B0/B1/B2/Full with RAGAS columns, and the results are in the work log and the PRD §5 table.
- This is the largest remaining code item. Split it into two PRs (graph step, then RAGAS).

### T6. #295 area classifier (after #311 is labelled)
- **Do:** when the team has filled in the labels (`eval/area-review/sample-v1-labelled.csv`, instructions in `eval/area-review/README.md`), run `pnpm ai:classify-areas -- --score ../../eval/area-review/sample-v1-labelled.csv`. It prints precision and recall per area. The classifier is `services/ai/src/caseguard_ai/taxonomy/classify.py`.
- **Known cause:** about 50k of the unclassified judgments are head-note-only records with no head-note text, so there's nothing to classify. Decide with the team whether to classify those from the title or the metadata, or to mark them `unknown`. Record the decision in a plan.
- **Done when:** the scores are posted on #295, and any classifier change keeps or raises them.

### T7. Release `staging` → `main`
- **Do:** follow [`branching-and-release.md`](branching-and-release.md) §6.
  1. Open a PR from `staging` to `main`.
  2. Move the `[Unreleased]` CHANGELOG section under a version heading.
  3. Tag after merge.
- **Done when:** `main` matches `staging`, and the tag exists.

### T8. Dependabot alert #125 (`cross-spawn`)
- **Do:** check which package pulls in `cross-spawn` with `pnpm why cross-spawn`. Bump that package, or add a `pnpm.overrides` entry `"cross-spawn": ">=7.1.0"` in the root `package.json`. Then `pnpm install` and `pnpm lint && pnpm typecheck && pnpm test`.
- **Done when:** the alert closes after the merge to `main`.

### T9. Deployed demo (M3)
- **What:** nothing is deployed. The Docker Compose stack (`pnpm stack:up`) runs everything, and a small VM with about 8 GB of RAM, or the API + web on a host with the AI service on a GPU box, is the simplest path. Record the URL and the steps in `GUIDE.md`.

## 3. Colab recipes

The notebook clones a branch into `/content/CaseGuard`. Colab has **no `pnpm`**: run every command as `!uv run --no-sync python -m caseguard_ai.<module> …` from `/content/CaseGuard/services/ai`. Paste each block into **one new cell** after steps 1–6 have run.

**Switch the clone to another branch** (no need to rerun the setup when the dependencies didn't change):
```python
%cd /content/CaseGuard
!git fetch --depth 1 origin <branch>
!git checkout -B <branch> FETCH_HEAD
!git log --oneline -1
%cd /content/CaseGuard/services/ai
```

**Retrieval sweep on dev** (fast, no answers generated; use it for tuning):
```python
!uv run --no-sync python -m caseguard_ai.eval.sweep --rewrite 0,1 --providers nvidia-nim
!uv run --no-sync python -m caseguard_ai.eval.sweep --rewrite 0,1 --providers nvidia-nim --language ur
!uv run --no-sync python -m caseguard_ai.eval.sweep --rewrite 0,1 --providers nvidia-nim --language roman_ur
```

**Dev B2 run, comparing a setting off and on** (about 1 h 15 min for all four):
```python
!rm -rf /content/runs && mkdir -p /content/runs
!uv run --no-sync python -m caseguard_ai.eval.run --rewrite off --providers nvidia-nim --out /content/runs/off
!uv run --no-sync python -m caseguard_ai.eval.run --providers nvidia-nim --out /content/runs/on
!uv run --no-sync python -m caseguard_ai.eval.run --providers nvidia-nim --language ur --out /content/runs/on
!uv run --no-sync python -m caseguard_ai.eval.run --providers nvidia-nim --language roman_ur --out /content/runs/on
!uv run --no-sync python -m caseguard_ai.eval.run compare /content/runs/off/*.json /content/runs/on/*-B2.json
```

**Held-out (measured) run** (only after a change is final; T1):
```python
!rm -rf /content/heldout && mkdir -p /content/heldout
!uv run --no-sync python -m caseguard_ai.eval.run --heldout --providers nvidia-nim --out /content/heldout
!uv run --no-sync python -m caseguard_ai.eval.run --heldout --providers nvidia-nim --language ur --out /content/heldout
!uv run --no-sync python -m caseguard_ai.eval.run --heldout --providers nvidia-nim --language roman_ur --out /content/heldout
!cd /content && zip -qr heldout.zip heldout
from google.colab import files; files.download("/content/heldout.zip")
```
- A dropped runtime loses `/content`. Download the run files **right after** each run.
- The runner refuses `--heldout` if `eval/testset/heldout.jsonl` doesn't match `FROZEN.sha256`. That's intended.

# Reference

## Hugging Face (`caseguard` org)

Set up (#151, done 2026-11-18): the org https://huggingface.co/caseguard and the private dataset `caseguard/corpus`. Members have **write**, managed at https://huggingface.co/organizations/caseguard/members.

**For each member (once):**
1. Create a **fine-grained** token (https://huggingface.co/settings/tokens) with write on `caseguard/corpus`, and adds it to `.env` only (never commit it):
   ```
   HF_TOKEN=hf_xxxxxxxx
   HF_CORPUS_REPO=caseguard/corpus
   ```
2. Install the CLI and log in:
   ```powershell
   uv tool install "huggingface_hub[cli]"
   hf auth login
   hf auth whoami      # should list caseguard
   ```

**What gets uploaded:** only two things, both so nobody has to repeat slow work.
- **The crawls** (`services/collector/data/partitions/<name>/`), so nobody re-scrapes.
- **The finished database** (one `corpus.dump` file, after embedding), so nobody re-embeds. Most teammates only need this one.

Code goes to GitHub. `.env` and tokens go nowhere. The models download themselves.

**Uploading the crawls** (#152; the partition's owner, with no crawl running and `services/collector` committed):
```powershell
pnpm data:push -- --snapshot shc-civil --no-upload   # pack and check only
pnpm data:push -- --snapshot shc-civil               # then publish
```
- It packs `data\partitions\<name>\` into `services/collector/.snapshots/<name>/<date>/`: `records.jsonl.gz`, `state.db`, `files.tar` (`raw\` + `text\`, uncompressed) and `manifest.json` (commit, runs, selection, counts, SHA-256 of every file).
- It refuses a dirty `services/collector`, a checksum or count mismatch, `.env`/key/token-looking files or text, files the collector didn't write, and `hf_*` records outside a bootstrap partition.
- It asks, then publishes to a new `snapshots/<name>/<date>[-N]/` and tags it `snap/<name>/<date>[-N]`. Put the result in [`PARTITIONS.md`](../../services/collector/PARTITIONS.md)'s Latest snapshot column.
- The tars uploaded by hand before #152 (`snapshots/pk-code-seed/2026-11-10/`) have no manifest: `data:status` lists them, but `data:pull` can't use them. Push a real snapshot of each partition.

**Uploading the database** (#154; only after `pnpm data:embed` has finished): run `pnpm data:dump`.
- It refuses an unfinished embed, and builds `corpus.dump` + `manifest.json` in `services/ai/.dumps/<today>/`.
- It asks before publishing to a new `dumps/<date>[-N]/`, and moves `dumps/LATEST` and tags it.
- Use `-- --freeze eval-frozen-N` for the dump behind an evaluation. The current pin is `eval-frozen-2` ([`eval/testset/README.md`](../../eval/testset/README.md)), so the next one is `eval-frozen-3`.
- Don't upload a `pg_dump` by hand: `data:pull` can't restore it.

**Downloading the database** (about 255 MB; the restore takes a few minutes):
```powershell
pnpm db:up
pnpm db:migrate
pnpm db:migrate:ai
pnpm data:pull -- --dump latest
pnpm ai:graph-build      # the knowledge graph isn't in the dump; about a minute
```
- `data:pull` checks the checksum, the migration revision and every dumped table's columns. It shows what you have and asks before replacing your local `corpus`. Your `app` and `ai` data are untouched.
- **Downloads that stall** (the dump, or the 2.3 GB models on first use): set `HF_HUB_DISABLE_XET=1` and run the command again.
- **On an 8 GB laptop**, the AI service's three models need about 5 GB of RAM, which doesn't fit next to Docker. Run the AI service on Colab instead: [`local-setup.md`, "Low on RAM?"](local-setup.md#low-on-ram-run-the-ai-service-on-colab). That notebook also restores the dump for itself.

**Downloading the crawls** (#152):
```powershell
pnpm data:status                                          # what's published, repo usage, your loaded corpus
pnpm data:pull -- --snapshot pk-code-seed                 # the latest; or --date 2026-11-28[-N]
pnpm data:pull -- --snapshot shc-criminal --with-files    # also files.tar: the PDFs and text
```
- It verifies every file against the manifest and unpacks into `services/collector/data/partitions/<name>/`. It refuses to replace a partition you already have unless you pass `--yes`.
- The app doesn't need the crawls, because the database dump has everything. They're only for rebuilding the corpus (next section), or for taking over a partition (with its `state.db`).

## Building a corpus on your own machine

**For the demo, a small corpus is enough** (about 15 minutes): the 8 seed laws only.
```powershell
cd services\collector
uv run python main.py --partition pk-code-seed
cd ..\..
pnpm db:up
pnpm db:migrate:ai
pnpm data:load -- <full path to services\collector\data\partitions\pk-code-seed> --snapshot local@<date>
pnpm data:embed        # downloads bge-m3 (about 2.3 GB) the first time; safe to stop and rerun
```

**For the full corpus** (hours: about 8 of them embedding), also crawl the judgments before loading:
```powershell
uv run python main.py --partition shc-meta            # about 10 minutes
uv run python tools/make_selection.py --from data/partitions/shc-meta --partition shc-criminal --n 3000 --source-snapshot shc-meta@<date>
uv run python tools/make_selection.py --from data/partitions/shc-meta --partition shc-civil --n 3000 --source-snapshot shc-meta@<date> --exclude tax_reference --exclude company_insolvency --exclude statutory_appeal --exclude succession_petition
uv run python main.py --partition shc-criminal --limit 300
uv run python main.py --partition shc-civil --limit 300
```
Then pass all four partition folders to one `pnpm data:load` command.

- **If downloads fail** because the court site is down: `--requeue-failed-downloads`, then rerun the partition.
- **The selection files** (`selections/shc-criminal.csv`, `shc-civil.csv`) aren't committed yet. The taxonomy is approved (#164), so they can go in their own PR now, and everyone gets the same judgments. Until then, each machine generates its own.

## Running the demo

1. Run `pnpm stack:up`.
2. In the admin console, enable a provider: Ollama with `OLLAMA_MODEL`, or NIM/Gemini with a key in `.env`.
3. In the Research Hub, ask "What is the punishment under s. 302 PPC?". You should get a cited answer with statuses.

The embedder, the reranker and the NLI checker download on first use: about 4.6 GB together, pinned to the revisions in `services/ai/src/caseguard_ai/config.py`. On an 8 GB laptop, use the Colab notebook instead ([`local-setup.md`](local-setup.md#low-on-ram-run-the-ai-service-on-colab)). The answer format on NIM was measured on the real laws on 2026-11-28 (#192, in the work log). The markers parse, both off-corpus questions return "Answerable: no", and the open problems are listed there. `pnpm research:ask -- "<question>" --providers nvidia-nim` runs the answer path from the terminal and shows the raw reply (#191).

## Open items (smaller)

- **Crawl snapshots (#152):** built. Each partition owner still has to push the first real snapshot of their partition.
- **`--full-text-first` for `data:embed`** (not built): embed the laws and full judgments before the 56k short head-notes, so a fresh corpus answers within minutes.
- **Collector follow-ups:**
  - add the 10 unmapped SHC case-type codes to `selections/matter_type_map.csv`, marked `confirmed=no`;
  - look into the "not a PDF" downloads (about 10%, maybe Word files);
  - records with status "invalid"/"duplicate" are re-processed on every run.
- **mypy:** CI only warns. `services/ai` has a few known errors in the test fakes (protocol mismatches in `tests/test_eval_run.py`). Fixing them is a good first task.

## How to work here (gotchas)

These all cost real time before. Read them once.

- **Branches and PRs** (CI enforces these):
  - branch off `staging`, with a name starting `feature/`, `fix/` or `docs/` (not `feat/`);
  - PR base `staging`, never `main`, one concern per PR;
  - PR titles are Conventional Commits, `type(scope): summary`:
    - type: `feat`, `fix`, `docs`, `test`, `chore`, …;
    - scope: one of web, api, ai, collector, contracts, infra, docs, eval, prd, deps, deps-dev;
    - `eval` is a scope, not a type;
  - squash-merge, and **never delete branches** (no `--delete-branch`).
- **Plans:** every non-trivial change gets `plans/NNNN-<issue>-<slug>.md`, with a status line at the top (`> **Status:** … · **Issue:** … · **PR:** …`). `ls plans/` shows the last number (0089 now). Rules: [`plans/README.md`](../../plans/README.md).
- **Docs after a merge:** add a heading to `work-log.md` and a line under `[Unreleased]` in `CHANGELOG.md`.
- **Prompts are versioned:** never edit `research/prompts/*_v1.py` once it's used. Add `*_v2.py`, switch to it, and record the version in traces and run files.
- **Held-out is sacred:** never edit `eval/testset/heldout.jsonl`, never copy its wording into dev, and never tune on it. `pnpm eval:testset -- check` catches edits and near-duplicates.
- **Running the DB tests locally:** about 250 `services/ai` tests are **skipped** unless `AI_TEST_DATABASE_URL` is set. CI runs them, so a green local run can still fail CI (#325 did). Before pushing an AI change:
  1. `pnpm db:up` (Docker);
  2. create a scratch database `caseguard_test` and run `infra/db/sql/bootstrap.sql` on it (see `.github/workflows/ci.yml` for the exact `psql` line);
  3. set `AI_TEST_DATABASE_URL=postgresql://caseguard_ai:<pw>@127.0.0.1:<port>/caseguard_test` and `APP_TEST_DATABASE_URL` likewise for `caseguard_app`;
  4. `cd services/ai && uv run pytest -q`.
  - Never point these URLs at the dev database: the tests truncate tables.
- **Fake gateways in tests:** with the query rewrite on, every answer makes a rewrite call first. The fakes in `tests/test_answer.py` and `tests/test_eval_run.py` answer it with an empty reply and keep it in `gateway.rewrites`. A new fake must do the same, or its scripted answer gets the rewrite prompt.
- **Windows:**
  - use `127.0.0.1`, not `localhost`, in database URLs (Python stalls on IPv6);
  - a native Postgres on 5432 has no pgvector, so the Docker database moves to 5433 (`POSTGRES_PORT=5433`);
  - **file encoding:** Windows PowerShell 5.1 `Get-Content`/`Set-Content` re-encode files and garbled `·`/`–` in a plan. Edit with your editor or the agent's edit tool, or with Python using `encoding="utf-8"`.
  - bash heredocs and `sed` can collapse `\\` in code, so prefer the editor for code.
- **TruffleHog** flags `user:pass@host` URLs even in tests, so build them from parts.
- **Colab:** sign in with the account that owns the notebook, and set `BRANCH` in the first cell. Commands are `!uv run --no-sync python -m …`, and `pnpm` doesn't exist there.
- **An existing Docker volume** needs `pnpm db:rebootstrap` once, then `pnpm db:migrate:ai`.
- **CHANGELOG/handoff merge conflicts:** keep both sides, then check `git diff --stat origin/staging` shows only your files.
