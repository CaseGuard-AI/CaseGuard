# AGENTS.md: rules for AI coding assistants in this repo

CaseGuard is a legal-research assistant for Pakistani law, built as a final-year project. It has four parts:
- `apps/web`: Next.js;
- `apps/api`: Express;
- `services/ai`: FastAPI, with retrieval, answers, a trust layer and evaluation;
- `services/collector`: the crawlers.

**What to work on:** [`docs/engineering/session-handoff.md`](docs/engineering/session-handoff.md), task cards T0–T9, in order. Do **one task per session**.
**How things run:** [`GUIDE.md`](GUIDE.md). **What it must do:** [`docs/PRD.md`](docs/PRD.md). **History:** [`docs/engineering/work-log.md`](docs/engineering/work-log.md).

## Workflow (CI enforces most of it)

1. `git switch staging && git pull`, then `git switch -c feature/<issue>-<slug>` (or `fix/…`, `docs/…`). Never commit to `staging` or `main`.
2. For anything bigger than a typo, write `plans/NNNN-<issue>-<slug>.md`, numbering on from the last file in `plans/`. Put a status line at the top: `> **Status:** In progress · **Issue:** #N · **PR:** –`.
3. Make the change. Add or adjust tests next to the existing ones (`services/ai/tests/`, `apps/*/test/`).
4. Run the checks in the next section. All must pass.
5. Open a PR to **`staging`** with a Conventional Commit title, `type(scope): summary`:
   - type: `feat`, `fix`, `docs`, `test`, `chore`, …;
   - scope: one of `web api ai collector contracts infra docs eval prd deps deps-dev`.
6. After the merge (squash, **never delete the branch**):
   - set the plan's status to Done with the PR number;
   - add a `work-log.md` heading and a `CHANGELOG.md` line under `[Unreleased]`.

## Checks before a PR

```bash
pnpm lint && pnpm typecheck && pnpm test           # JS/TS
pnpm --filter ./apps/web run build                 # when apps/web changed
cd services/ai && uv run ruff check . && uv run ruff format --check . && uv run pytest -q
```

About 250 `services/ai` tests are skipped without `AI_TEST_DATABASE_URL`, and CI runs them. For any change under `services/ai/src/caseguard_ai/research`, `retrieval` or `eval`, run them locally against a scratch database ("Running the DB tests locally" in the handoff), or expect CI to find what you missed.

## Hard rules

- **Never edit `eval/testset/heldout.jsonl`**, never copy its questions into dev, and never tune on held-out results. Use `--heldout` only for final measured runs.
- **Prompts are versioned.** Don't change `services/ai/src/caseguard_ai/research/prompts/*_vN.py` in place. Add `*_vN+1.py`.
- **Retrieval and prompt changes need evidence.** Run a dev `eval:sweep` (retrieval) or a dev `eval:run` (answers) with the old and new setting, and write the numbers in the plan. Any row that loses its gold section blocks the change.
- **No secrets in git:** `.env`, API keys, tokens. TruffleHog runs on every PR.
- **Database URLs use `127.0.0.1`,** never `localhost` (Windows/IPv6 stalls). Tests never point at the dev database.
- **Edit files with your edit tool,** not PowerShell `Set-Content` or `sed`. Both have corrupted non-ASCII text and backslashes here.

## Running the models

The AI service needs about 5 GB of RAM for its models. On small laptops, run it and every eval on Colab (`notebooks/colab-ai-service.ipynb`). Colab has no `pnpm`: use `!uv run --no-sync python -m caseguard_ai.<module> …` from `/content/CaseGuard/services/ai`. Copy-paste recipes are in the handoff §3.
