# CaseGuard guide

How to run CaseGuard, and what each part does. This page is for teammates and examiners. It is short on purpose and links to the detailed docs.

## Contents

1. [What CaseGuard is](#1-what-caseguard-is)
2. [What does what](#2-what-does-what)
3. [Running it](#3-running-it)
4. [Data](#4-data)
5. [Script reference](#5-script-reference)
6. [Checks before a PR](#6-checks-before-a-pr)
7. [Evaluation](#7-evaluation)
8. [Troubleshooting](#8-troubleshooting)
9. [Where to read next](#9-where-to-read-next)

## 1. What CaseGuard is

CaseGuard is a legal research and drafting workspace for Pakistani law. A lawyer asks a question and gets an answer built from statutes and judgments in the corpus. Every citation goes through a trust layer, which checks that the quoted text exists in the source and supports the claim. Each citation then shows a status (*Verified*, *Needs review* or *Unverified*) and a last-verified date. Around that sit cases, document uploads, precedent search, drafting and a procedural linter. Scope and requirements: [PRD](docs/PRD.md).

```mermaid
flowchart TD
  B[Browser] --> W["apps/web<br/>Next.js :3000"]
  W -- "REST /api/v1" --> A["apps/api<br/>Express :4000"]
  A -- "REST /ai/v1 + service token<br/>(internal only)" --> AI["services/ai<br/>FastAPI :8000"]
  A --> DB[("PostgreSQL 17 + pgvector<br/>schemas: app, pgboss, corpus, ai")]
  AI --> DB
  C["services/collector<br/>crawler CLI"] -- "JSONL, then pnpm data:load" --> DB
  K["packages/contracts<br/>OpenAPI api.v1 + ai.v1"] -. "contract for" .-> W
  K -. "contract for" .-> A
  K -. "contract for" .-> AI
```

- The browser talks only to `apps/api`. Only `apps/api` talks to `services/ai` ([ADR-0002](docs/adr/0002-two-backends-with-strict-boundary.md)).
- `apps/api` makes every access decision. `services/ai` trusts the service token and the scope it is sent, and applies that scope inside SQL.
- One database, separate schemas. Each schema has one owner and one migration tool:

| Schema | Owner (DB role) | Migrations | Holds |
|---|---|---|---|
| `app` | `apps/api` (`caseguard_app`) | Drizzle, `pnpm db:migrate` | users, cases, documents, drafts, lint reports, settings, keys, notifications, audit |
| `pgboss` | `apps/api` | created by `infra/db/sql/bootstrap.sql` | background job queue (pg-boss) |
| `corpus` | `services/ai` + collector (`caseguard_ai`) | Alembic, `pnpm db:migrate:ai` | statutes, judgments, chunks and embeddings, knowledge graph, section versions |
| `ai` | `services/ai` (`caseguard_ai`) | Alembic, `pnpm db:migrate:ai` | answer traces, citations, verifications (the trust store), case-file chunks, ingestions |

## 2. What does what

| Part | Purpose | Port | Main folders | README |
|---|---|---|---|---|
| `apps/web` | Next.js frontend: all screens, English and Urdu (RTL) | 3000 | `src/app`, `src/components`, `src/lib`, `messages/` | [apps/web](apps/web/README.md) |
| `apps/api` | Express API: auth, roles, the access decision, cases, documents, drafts, lint reports, settings, keys, notifications, audit, jobs | 4000 (`API_PORT`) | `src/<feature>/`, `src/db`, `src/jobs`, `drizzle/`, `test/` | [apps/api](apps/api/README.md) |
| `services/ai` | FastAPI: retrieval, trust layer, model gateway, research answers, Urdu flow, graph and precedents, temporal, drafting, linter, document ingestion, eval runner | 8000 (not published in Docker) | `src/caseguard_ai/<module>/`, `migrations/`, `tests/` | [services/ai](services/ai/README.md) |
| `services/collector` | Crawls official sources with provenance, by partition, and publishes snapshots | none (CLI) | `scrapers/`, `extractors/`, `pipeline/`, `snapshots/`, `selections/`, `tools/` | [services/collector](services/collector/README.md) |
| `packages/contracts` | OpenAPI specs (`api.v1`, `ai.v1`), generated TS types, case taxonomy | none | `openapi/`, `generated/`, `taxonomy/` | [packages/contracts](packages/contracts/README.md) |
| Database | PostgreSQL 17 + pgvector, in Docker or native | 5432 (`POSTGRES_PORT`) | `infra/db/` | [Local setup](docs/engineering/local-setup.md) |
| Mailpit | Catches the email the api sends in development | 8025 (UI), 1025 (SMTP) | `docker-compose.yml` | [Local setup](docs/engineering/local-setup.md#option-a-docker-for-the-database-only-easiest) |
| `eval/` | Test set (60 dev, 40 frozen held-out) and run files | none | `testset/`, `runs/` (git-ignored), `area-review/` | [eval](eval/README.md) |
| `notebooks/` | Colab notebook that runs `services/ai` on a free GPU | none | | [Local setup](docs/engineering/local-setup.md#low-on-ram-run-the-ai-service-on-colab) |
| `scripts/` | Repo tooling: setup, DB bootstrap, data commands, screenshots, Urdu review | none | | [Screenshots](docs/screenshots/README.md) |
| `plans/` | One saved plan per issue, `NNNN-<issue>-<slug>.md` | none | | [plans](plans/README.md) |

## 3. Running it

Full details, including Windows notes: [docs/engineering/local-setup.md](docs/engineering/local-setup.md).

### Prerequisites

- Node.js 24 (`.nvmrc`) and pnpm
- uv (it installs Python 3.12 itself)
- Docker Desktop, **or** PostgreSQL 17 with pgvector

### First run

```bash
git clone https://github.com/CaseGuard-AI/CaseGuard.git && cd CaseGuard
git switch staging
pnpm setup            # creates .env, runs pnpm install and uv sync for services/ai and services/collector
```

Open `.env` and replace every `change-me-…` value. `pnpm setup` is safe to re-run after every pull.

### Database: pick one

| Option | Commands | Notes |
|---|---|---|
| Docker (easiest) | `pnpm db:up` | `pgvector/pgvector:pg17`. Bootstrap runs on first start. |
| Native Postgres | `pnpm db:bootstrap` | Needs pgvector. A native Windows install usually lacks it: see [Install pgvector](docs/engineering/local-setup.md#install-pgvector). |
| Both on one machine | `POSTGRES_PORT=5433`, then `pnpm db:up` | Native Postgres keeps 5432, Docker moves to 5433. Change `:5432` to `:5433` in `API_DATABASE_URL`, `AI_DATABASE_URL` and `PKLEGAL_DATABASE_URL`. |

Then create the tables:

```bash
pnpm db:migrate       # app schema (Drizzle)
pnpm db:migrate:ai    # corpus and ai schemas (Alembic)
```

### Run the services

**Windows, one click:** after the first run above (setup, `.env`, and once `pnpm data:pull` for the corpus), double-click `start.bat` and later `stop.bat`. `start.bat` starts the Docker database, runs both migrations, opens a titled window each for ai, api and web, and opens http://localhost:3000. `stop.bat` closes those windows, frees ports 3000/4000/8000 and stops the database container (its data stays). With `COLAB_AI_URL` set in `.env`, the AI service runs on Colab instead ([below](#ai-service-on-colab-low-ram)). The same commands are `pnpm start` and `pnpm stop`.

```bash
pnpm dev              # web :3000, api :4000, ai :8000, with prefixed logs
pnpm dev:web          # or one at a time
pnpm dev:api
pnpm dev:ai
```

Open http://localhost:3000. To get an Admin account: `pnpm db:create-admin --email <email> --name "<name>"`. Then, in the admin console, enable a model provider configured in `.env` (`LLM_GENERATION_*`, or `OLLAMA_MODEL`). Test the provider first with `pnpm llm:check`. Research, precedents and drafting answer 503 until a corpus is loaded ([§4](#4-data)) and a provider is enabled.

For email in development, run `docker compose up -d mailpit` and read the mail at http://localhost:8025.

### Full Docker stack

```bash
pnpm stack:up         # db, ai, api, web and mailpit, built and healthy
pnpm stack:down
```

web is on http://localhost:3000 and the api on http://localhost:4000/api/v1. `ai` publishes no port: only `api` can reach it. Details: [local-setup §7](docs/engineering/local-setup.md#7-full-docker-stack-production-like).

### AI service on Colab (low RAM)

The AI service loads three models that need about 5 GB of RAM. On an 8 GB laptop, run it on Colab with [`notebooks/colab-ai-service.ipynb`](notebooks/colab-ai-service.ipynb), put the link it prints in `COLAB_AI_URL` in `.env`, set `AI_SERVICE_TOKEN` to the notebook's secret, and run `start.bat`: it starts only the database, api and web, and points the api at Colab. Without the launcher, set `AI_SERVICE_URL` to the link and run `pnpm dev:web` and `pnpm dev:api` only. Steps: [local-setup, "Low on RAM?"](docs/engineering/local-setup.md#low-on-ram-run-the-ai-service-on-colab).

## 4. Data

The corpus is shared through a private Hugging Face dataset (`HF_CORPUS_REPO`, default `caseguard/corpus`). Set `HF_TOKEN` in `.env`. Background: [data-storage spec](docs/engineering/data-storage.md) and [session handoff](docs/engineering/session-handoff.md#hugging-face-caseguard-org).

### Restore the corpus (most people)

```bash
pnpm db:migrate:ai                       # data:pull refuses a dump from another Alembic revision
pnpm data:pull -- --dump latest          # or a date, or eval-frozen-2 for eval runs
pnpm ai:graph-build                      # the knowledge graph is not in the dump
```

The current dump is `dumps/2026-11-28-4`, also tagged `eval-frozen-2`. A restore replaces only the `corpus` schema. Your `app` and `ai` data stay.

### Data commands

| Command | What it does |
|---|---|
| `pnpm data:status` | Lists published snapshots and dumps, the repo's storage use, and the corpus loaded locally |
| `pnpm data:pull -- --dump <latest\|date\|eval-frozen-N>` | Downloads and restores a corpus dump |
| `pnpm data:pull -- --snapshot <partition>` | Downloads a collector crawl (add `--with-files` for the PDFs) |
| `pnpm data:push -- --snapshot <partition>` | Packs and publishes a crawl (`--no-upload` checks only) |
| `pnpm data:load -- <dir or records.jsonl>` | Loads collector output into `corpus.documents` |
| `pnpm data:embed` | Chunks and embeds the corpus with bge-m3. Slow; safe to stop and re-run. |
| `pnpm data:dump` | Builds and publishes a corpus dump (the integrator only) |

Building a corpus from scratch instead: [session handoff, "Building a corpus"](docs/engineering/session-handoff.md#building-a-corpus-on-your-own-machine).

### Migrations

| Command | Schema |
|---|---|
| `pnpm db:migrate` | `app` (Drizzle, run as `caseguard_app`) |
| `pnpm db:migrate:ai` | `corpus` and `ai` (Alembic, run as `caseguard_ai`) |
| `pnpm db:migrate:ai:down` | Back one Alembic revision |
| `pnpm db:rebootstrap` | Re-runs the role and schema bootstrap on an existing Docker volume |

The Docker images for api and ai migrate on start.

### Derived data

| Command | What it does |
|---|---|
| `pnpm ai:graph-build` | Builds the knowledge graph (citation, section and amendment edges). Run it after every load or dump restore. |
| `pnpm ai:classify-areas` | Labels each judgment with an area of law (taxonomy v1). `--dry-run` prints the distribution. See [case-taxonomy.md](docs/engineering/case-taxonomy.md). |
| `pnpm temporal:load` | Loads curated section histories from `services/ai/temporal/*.yaml`. Then run `ai:graph-build`. |
| `pnpm temporal:as-of -- <act> <section> <date>` | Prints the version of a section in force on a date |

No real section histories are curated yet. The format and rules: [temporal-curation.md](docs/engineering/temporal-curation.md). Section versions are not in the corpus dump, so reload them after a restore.

## 5. Script reference

Every script in the root `package.json`. Pass arguments after `--`, for example `pnpm eval:run -- --baseline B2`.

| Script | What it does |
|---|---|
| `setup` | Checks node, pnpm and uv; creates `.env`; installs JS deps and both Python venvs |
| `db:up` | Starts the Docker database |
| `db:down` | Stops the Docker containers (`docker compose down`) |
| `db:bootstrap` | Creates the database, roles and schemas on a native Postgres |
| `db:migrate` | Runs the `app` schema migrations |
| `db:migrate:ai` | Runs the `corpus` and `ai` Alembic migrations |
| `db:migrate:ai:down` | Rolls back one Alembic revision |
| `db:rebootstrap` | Re-runs the bootstrap inside the Docker database |
| `db:create-admin` | Makes an existing user Admin, or creates one |
| `data:load` | Loads collector JSONL into `corpus.documents` |
| `data:embed` | Chunks and embeds the corpus |
| `data:dump` | Builds and publishes a corpus dump |
| `data:pull` | Restores a dump (`--dump`) or downloads a crawl (`--snapshot`) |
| `data:push` | Publishes a crawl snapshot |
| `data:status` | Shows published snapshots and dumps and the loaded corpus |
| `eval:testset` | Checks or freezes the test set (`check`, `check --corpus`, `freeze`) |
| `eval:run` | Runs the B0/B1/B2 baselines, or `compare` / `compare-lang` |
| `mail:check` | Sends one test email with the SMTP settings in `.env` |
| `stack:up` | Builds and starts the full Docker stack, and waits until it is healthy |
| `stack:down` | Stops the full Docker stack |
| `dev` | Runs web, api and ai together |
| `dev:web` | Runs `apps/web` on :3000 |
| `dev:api` | Runs `apps/api` on :4000 |
| `dev:ai` | Runs `services/ai` on :8000 with reload |
| `gen:contracts` | Regenerates TS types from `packages/contracts/openapi/api.v1.yaml` |
| `llm:check` | Sends one test prompt to a configured model provider (`--role judge`, `--list-models`) |
| `research:ask` | Runs the answer path from the terminal and shows the raw reply |
| `ai:support-eval` | Scores the citation support checker on 46 hand-labelled pairs |
| `ai:graph-build` | Builds the knowledge graph |
| `temporal:load` | Loads curated section histories |
| `temporal:as-of` | Looks up a section's version on a date |
| `ai:classify-areas` | Labels judgments with an area of law |
| `lint` | ESLint in every JS workspace |
| `typecheck` | TypeScript checks in every JS workspace |
| `test` | Vitest in every JS workspace |
| `test:py` | pytest for `services/ai` and `services/collector` |
| `format` | Prettier in every JS workspace |
| `screenshots` | Captures the UI screenshots with Playwright ([docs/screenshots](docs/screenshots/README.md)) |
| `screenshots:typecheck` | Type-checks the screenshot script |

## 6. Checks before a PR

```bash
pnpm lint && pnpm typecheck && pnpm test             # JS/TS workspaces
pnpm --filter ./apps/web run build                   # next build; catches errors the typecheck misses
pnpm test:py                                         # pytest for ai and collector
cd services/ai && uv run ruff check . && uv run ruff format --check .
```

- After a contract change, run `pnpm gen:contracts` and commit `packages/contracts/generated/`. CI fails when it is stale.
- Some `services/ai` tests need `AI_TEST_DATABASE_URL` (and `APP_TEST_DATABASE_URL`) pointing at a separate, bootstrapped test database. See [services/ai README](services/ai/README.md#database-corpus-and-ai-schemas-alembic).
- CI runs these checks on every PR into `staging`. Branch, PR and merge rules: [CONTRIBUTING.md](CONTRIBUTING.md) and [branching-and-release.md](docs/engineering/branching-and-release.md).

## 7. Evaluation

The test set has 100 extractive questions over the seed statutes: 60 dev and 40 held-out, half civil and half criminal, 10% unanswerable. Details: [eval/README.md](eval/README.md) and [eval/testset/README.md](eval/testset/README.md).

| Baseline | Pipeline |
|---|---|
| B0 | The LLM alone, no retrieval |
| B1 | Dense retrieval only, then the trust layer |
| B2 | Hybrid search + RRF + rerank (production), then the trust layer |

"Full" (B2 + graph) and RAGAS are not run yet.

```bash
pnpm data:pull -- --dump eval-frozen-2               # the corpus the test set is pinned to
pnpm eval:run -- --baseline B2 --limit 3             # smoke run on 3 dev questions
pnpm eval:run -- --baseline all --providers nvidia-nim
pnpm eval:run -- compare                             # table over every run in eval/runs/
```

**FR-LANG-1 (Urdu and Roman Urdu).** 15 rows also have Urdu and Roman-Urdu phrasings, machine-written and awaiting native review (#105). Run the same baseline in each language, then compare the cited sections:

```bash
pnpm eval:run -- --baseline B2
pnpm eval:run -- --baseline B2 --language ur         # or roman_ur
pnpm eval:run -- compare-lang eval/runs/<english>.json eval/runs/<...>-B2-ur.json
```

Use B1 or B2 for this check, not B0.

**Held-out rules.**

- `heldout.jsonl` was frozen on 2026-11-28 (`FROZEN.sha256`, tag `eval-heldout-v1`). Never edit it: `pnpm eval:testset -- check` fails if it changes.
- Use `--heldout` for measured runs only. Develop and tune on dev. The runner refuses `--heldout` if the file doesn't match its hash.
- Restore `eval-frozen-2` before a measured run. A run whose corpus doesn't match the pin records `corpus.label_mismatch` and doesn't count as measured.
- Eval runs write nothing to the database. Run files go to the git-ignored `eval/runs/`.

## 8. Troubleshooting

| Problem | Fix |
|---|---|
| Python commands (migrations, `data:*`, tests) hang or take minutes | On Windows, `localhost` makes psycopg try IPv6 `::1` first, and Docker publishes Postgres on `127.0.0.1` only. Use `127.0.0.1` instead of `localhost` in `AI_DATABASE_URL`, `PKLEGAL_DATABASE_URL` and the test database URLs. |
| Connected to the wrong database, or `type "vector" does not exist` | A native Postgres and Docker both want 5432. Set `POSTGRES_PORT=5433` and use `:5433` in the three `*_DATABASE_URL`s. A native Postgres without pgvector can't hold the `corpus` schema. On an old Docker volume, run `pnpm db:rebootstrap` once, then `pnpm db:migrate:ai`. |
| `uv not found on PATH` | Install uv (`winget install astral-sh.uv` on Windows) and open a new terminal so PATH updates. `pnpm setup`, `dev:ai`, `test:py` and every `data:*`, `db:migrate:ai` and `eval:*` script call it. |
| `test_tiff_frames_are_rendered_one_at_a_time` fails in `services/ai` | It needs Pillow, which comes with the `ocr` extra. Run `uv sync --all-extras --dev` in `services/ai` (`pnpm setup` does this). |
| Research, precedents or drafting answer 503 | No corpus loaded, no provider enabled in the admin console, or the AI service is down. See [§3](#run-the-services) and [§4](#4-data). |
| Model or dump downloads stall | Set `HF_HUB_DISABLE_XET=1` and run the command again. |
| The api won't start after updating `.env` | `KEY_ENCRYPTION_KEY` must be empty or base64 of 32 bytes. See the command in `.env.example`. |

More: [handoff gotchas](docs/engineering/handoff.md#5-gotchas) and [session handoff gotchas](docs/engineering/session-handoff.md#how-to-work-here-gotchas).

## 9. Where to read next

| Document | For |
|---|---|
| [PRD](docs/PRD.md) | Scope, requirements, milestones |
| **[Session handoff](docs/engineering/session-handoff.md)** | **Start here:** where the work stands, and task cards T0–T9 with exact commands |
| [`AGENTS.md`](AGENTS.md) | Rules for AI coding assistants (Claude Code, Copilot, Antigravity, …) |
| [Team handoff](docs/engineering/handoff.md) | Older team-level handoff and roles |
| [CHANGELOG](CHANGELOG.md) | What has been built, change by change |
| [Local setup](docs/engineering/local-setup.md) | Full setup, with and without Docker |
| [Contributing](CONTRIBUTING.md) and [branching & release](docs/engineering/branching-and-release.md) | How to work in this repo |
| [ADRs](docs/adr/) | Architecture decisions |
| [`CONTEXT.md`](CONTEXT.md) | Glossary: partition, snapshot, dump, integrator |
| [Data-storage spec](docs/engineering/data-storage.md) | Where the corpus, dumps and uploads live |
| [Screenshots](docs/screenshots/README.md) | Every screen, regenerated by script |
| Service READMEs | [web](apps/web/README.md), [api](apps/api/README.md), [ai](services/ai/README.md), [collector](services/collector/README.md), [contracts](packages/contracts/README.md) |
