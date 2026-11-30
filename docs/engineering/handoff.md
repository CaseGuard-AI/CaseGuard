# Handoff: start here

> **Status:** Living document. §1 refreshed 2026-12-01; §2, §3 and §5 updated 2026-12-01. **Whoever finishes an item below updates this page in the same PR**, so the next person always starts from the truth.

This page tells whoever picks up work next where the project stands and what to do first. Owners aren't fixed: pick the next free item, assign yourself, and go.

## 1. Where we are

| Area | State | Read |
|---|---|---|
| **Stream A** (`apps/web`, `apps/api`) | **Done for the prototype:** auth, settings, user keys, admin console, Research Hub, cases, documents, notifications, precedent search, drafting studio and linter screens (#97–#108). | [Stream A roadmap](stream-a-roadmap.md) |
| **Data storage** | **Built.** Hugging Face corpus repo (#151), snapshots (#152) and dumps (#154), behind `pnpm data:*`. | [Data-storage spec](data-storage.md), [`CONTEXT.md`](../../CONTEXT.md) |
| **Collector** (`services/collector`) | **Works on the live sites** (#147), by partition (#153). The Supreme Court blocks automated access, so it stays disabled (#17). | [Collector README](../../services/collector/README.md) |
| **AI path** (`services/ai`) | **Built:** load, embed, hybrid retrieval, answers with the existence and support checks, model gateway, knowledge graph and precedent search, drafting, linter, document ingestion, Urdu / Roman-Urdu flow, temporal machinery (no curated histories yet), eval runner (B0/B1/B2). The held-out test set is frozen (#22). | [PRD §16.2](../PRD.md#162-milestones), [CHANGELOG](../../CHANGELOG.md) |
| **Corpus** | Shared as dump `dumps/2026-11-28-4` (tag `eval-frozen-2`): seed statutes and SHC judgments, 56,658 documents. Restore it with `pnpm data:pull -- --dump latest`. | [Guide §4](../../GUIDE.md#4-data), [session handoff](session-handoff.md) |

**Measured facts that shape the work (from #139):**
- PDFs average about 270 KB, and **none of the 37 sampled were scans**, so OCR is a fallback, not a main stage.
- About 10k judgments plus the seed statutes come to about 3 GB of snapshots and a dump of about 1 GB.
- **Civil judgments are 2% or less of SHC's reported listings** (#148).

## 2. Start here: open work

The original critical path is done: #147, #151, #15, #153, #152, #16 → #18 → #19 → #20, #154, #22 and #17 (SCP is blocked by the site). See the [CHANGELOG](../../CHANGELOG.md). What is left:

| # | Item | What | Where to begin |
|---|---|---|---|
| 1 | **#303** | Urdu / Roman-Urdu questions on SRA s.42 miss the gold section in retrieval (heldout-031). PR #307 searches Urdu-script questions in English too; the issue is still open. | [Plan 0084](../../plans/0084-303-sra-declaration-retrieval.md) |
| 2 | **#308** | An English question on the SRA s.42 proviso misses the gold section (dev-062). | The issue |
| 3 | **#295** | The area classifier leaves 98.8% of judgments unclassified. | The issue, [`case-taxonomy.md`](case-taxonomy.md) |
| 4 | **GraphRAG / Full baseline** | The graph step in answers (PRD §9.3, FR-RES-3) is not built, so the Full baseline (B2 + graph) can't run. | [PRD §9.3](../PRD.md#93-graphrag-use) |
| 5 | **RAGAS** | Not run yet. | [PRD §11](../PRD.md#11-evaluation-specification) |
| 6 | **Deployed demo** | No deployment yet. Needs a hosting choice (§3). | — |
| 7 | **staging → main release** | `main` was last released on 2026-10-23 (`v0.1.0-alpha.1`); `staging` is 144 commits ahead. | [Branching & release](branching-and-release.md) |

## 3. Non-code actions (people, not PRs)

| Action | Why | Who |
|---|---|---|
| ~~**Case taxonomy proposal**~~ **Done:** approved by the supervisor (#164), in [`case-taxonomy.md`](case-taxonomy.md). | — | — |
| ~~**#148**: are there enough civil judgments?~~ **Done:** the full `shc-meta` crawl (#153) found 9,491 civil judgments (16.8%), so the 3–5k target can be met. | — | — |
| **LHC permission letter** | LHC is off-limits without permission, and replies take weeks (PRD §15) | Team lead |
| **Real contact address in `PKLEGAL_USER_AGENT`** (a team email) | Court admins then email us instead of blocking us. `.env.example` still has a placeholder. | Whoever crawls next |
| **Choose demo hosting** | It decides the demo's upload storage (Supabase preferred) and whether the demo restores a dump | Team |

## 4. How to pick up an issue

1. **Claim it:** assign yourself on GitHub. An assigned issue is taken.
2. **Branch** off an up-to-date `staging`. The prefix must be `feature/`, `fix/`, `docs/`, `chore/`, `refactor/`, `test/`, `perf/`, `ci/`, `build/` or `revert/`; CI rejects others. Name it correctly before pushing, because renaming a PR's branch closes the PR.
3. **Plan:** save your plan as `plans/NNNN-<issue#>-<slug>.md` with a status line (see [`plans/README.md`](../../plans/README.md)).
4. **PR to `staging`:** conventional title (`fix(collector): …`), CI green.
5. **Merge:** squash-merge, and **never delete the branch**. Merging needs the repo lead's OK.
6. **Update this page** in the same PR if you finished or changed an item above.

Full rules: [Contributing](../../CONTRIBUTING.md), [Branching & release](branching-and-release.md).

## 5. Gotchas

- **A Docker volume created before #15 needs `pnpm db:rebootstrap` once, then `pnpm db:migrate:ai`.** Bootstrap only runs when a Docker volume is first created, and #15 added a grant (`caseguard_ai` needs USAGE on `public` to see pgvector's `vector` type). Without it the migration fails with `type "vector" does not exist`.
- **`localhost` is slow for Python on Windows:** psycopg tries IPv6 `::1` first, and Docker publishes Postgres on `127.0.0.1` only, so every connection can stall 10 s or more (a migration took over 2 minutes). Use `127.0.0.1` in `AI_DATABASE_URL` and test URLs.
- **pgvector on Windows:** a natively installed Postgres often lacks pgvector. Use the Docker DB (`pnpm db:up`). If a native Postgres already holds port 5432, map Docker to another port (e.g. 5433) and update the `*_DATABASE_URL`s in `.env`. See [Local setup](local-setup.md).
- **Pakistan Code TLS:** fixed in #147. The collector trusts certifi plus `services/collector/certs/extra-intermediates.pem`. Never disable verification; if another host sends a broken chain, add its missing intermediate (from the leaf's AIA URL) to that file.
- **Collector output is git-ignored** (`services/collector/data/`, `data_*/`). Never commit corpus data. It is shared through snapshots (#152) only.
- **Head-note-only records:** where SHC links no judgment file (or the file is unusable), the record holds only the table row, with `raw.headnote_only: true` and a note saying why (#147). Never index it as a full judgment.
- **Third-party data** (`hf_*` bootstrap datasets) is never cited as official, and gets its own partition (spec §3).
- **PowerShell 5.1** mangles quoted `git commit -m` here-strings. Use `git commit -F <file>` from Git Bash.

## 6. Key documents

| Document | For |
|---|---|
| [PRD](../PRD.md) | Scope, priorities, requirements, milestones |
| [Guide](../../GUIDE.md) | How to run everything, what each part does, every script, checks, eval and troubleshooting |
| [Data-storage spec](data-storage.md) | Where the corpus, dumps and uploads live, and the planned `data:*` commands |
| [`CONTEXT.md`](../../CONTEXT.md) | Glossary: partition, corpus snapshot, corpus dump, integrator, user upload |
| [Collector README](../../services/collector/README.md) | Sources, data model, CLI, known limitations |
| [ADR-0002](../adr/0002-two-backends-with-strict-boundary.md) | Which service owns which schema |
| [Stream A roadmap](stream-a-roadmap.md) | Web/API work left, in order |
| [Local setup](local-setup.md) | Running everything with or without Docker |
| Wayfinder map #137 (closed) | The decision trail behind the data-storage spec |
