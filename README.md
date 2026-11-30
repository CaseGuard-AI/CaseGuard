# CaseGuard AI

**A verifiable legal research and drafting workspace for Pakistani law.** Every citation is checked against an official source and shown with a status (*Verified · Needs review · Unverified*) and a last-verified date.

Final Year Project, Department of Computer Science, FAST-NUCES Lahore. Supervisor: Dr. Arshad Ali.

> **Status:** working prototype, pre-release (last tag `v0.1.0-alpha.1`). Built on `staging`:
> - auth with Lawyer, Researcher and Admin roles, settings, user API keys and an admin console;
> - the Research Hub: answers in English, Urdu or Roman Urdu, with every citation checked for existence and support (NLI, with an LLM judge as fallback) and shown with a status;
> - cases, document upload and ingestion, and notifications;
> - precedent search over a knowledge graph, drafting with three templates, and a procedural linter;
> - a shared corpus of seed statutes and Sindh High Court judgments (about 56,700 documents), restored from a database dump;
> - an eval runner for baselines B0, B1 and B2, with a frozen held-out test set.
>
> Not done yet: graph expansion inside research answers, the Full baseline and RAGAS, curated statute histories (the temporal machinery is built), native-speaker review of the Urdu, and a deployed demo. Details: [CHANGELOG](CHANGELOG.md) and the [handoff](docs/engineering/handoff.md).

## Documentation

| Document | Purpose |
|---|---|
| [**PRD**](docs/PRD.md) | What we're building, priorities, requirements and the delivery plan. **Start here.** |
| [**Guide**](GUIDE.md) | How to run everything, what each part does, every script, checks, eval and troubleshooting |
| [**Handoff: start here**](docs/engineering/handoff.md) | Where the work stands and what to pick up next |
| [Contributing](CONTRIBUTING.md) | How to work in this repo |
| [Branching & release](docs/engineering/branching-and-release.md) | `main` / `staging` / feature-branch model, PR rules, releases, hotfixes |
| [ADRs](docs/adr/) | Architecture decision records |
| Deliverables | [Proposal (PDF)](docs/deliverables/CaseGuard_AI_Proposal.pdf) and [Deliverable II report (DOCX)](docs/deliverables/CaseGuard_AI_Deliverable_II_Report.docx) |

## Repository layout

```
.
├── apps/
│   ├── web/              Next.js frontend, English and Urdu (Stream A)
│   └── api/              Express API: auth, cases, documents, drafts, access decisions, jobs (Stream A)
├── services/
│   ├── ai/               FastAPI: retrieval, trust layer, graph, temporal, drafting, linter, ingestion, eval runner (Stream C)
│   └── collector/        Provenance-tracked legal data collector (Stream B)
├── packages/
│   └── contracts/        OpenAPI contracts between services, generated types, case taxonomy (shared)
├── eval/                 Evaluation test set (dev + frozen held-out) and run files
├── plans/                One saved plan per issue (NNNN-<issue>-<slug>.md)
├── docs/                 PRD, ADRs, engineering docs, deliverables, screenshots
├── infra/db/             Database bootstrap: roles, schemas, pgvector
├── notebooks/            Colab notebook that runs services/ai on a GPU
├── scripts/              Repo tooling: setup, DB bootstrap, data commands, screenshots, branch protection
├── .github/              CI workflows, PR/issue templates, CODEOWNERS, Dependabot
└── docker-compose.yml    Local stack: db, ai, api, web, mailpit
```

## Branches

| Branch | Meaning |
|---|---|
| `main` | Tagged releases only |
| `staging` | Integration branch and the **default** branch. All PRs target it. |
| `feature/*`, `fix/*`, `chore/*`, `docs/*` … | Short-lived work branches cut from `staging` |

## Quick start

Needs Node.js 24, pnpm, uv, and Docker or PostgreSQL 17 with pgvector.

```bash
pnpm setup            # .env, pnpm install, Python venvs; then replace the change-me values in .env
pnpm db:up            # Postgres + pgvector in Docker (native Postgres: pnpm db:bootstrap)
pnpm db:migrate       # app schema
pnpm db:migrate:ai    # corpus and ai schemas
pnpm dev              # web :3000, api :4000, ai :8000
```

To load the shared corpus, run the full Docker stack or run the AI service on Colab, see the [**Guide**](GUIDE.md).
