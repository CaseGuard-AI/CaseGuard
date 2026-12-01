> **Status:** Done · **Issue:** [#316](https://github.com/CaseGuard-AI/CaseGuard/issues/316) · **PR:** [#318](https://github.com/CaseGuard-AI/CaseGuard/pull/318)

# One-click start and stop on Windows (`start.bat` / `stop.bat`)

## Context
Starting the project took five or more commands across several terminals. Using the AI service on Colab also meant editing `AI_SERVICE_URL` in `.env` and remembering to change it back. The team wanted one double-click to bring the project up, with the Colab link set in `.env` beforehand.

## Decisions
- When a Colab link is set, Colab runs the whole AI service: `notebooks/colab-ai-service.ipynb`, step 10's trycloudflare link. Nothing calls a remote embedder or reranker.
- `start.bat` starts the database, api and web, and starts the AI service locally only when `COLAB_AI_URL` is empty. One-time setup (`pnpm setup`, `pnpm data:pull`) stays manual.

## Change
- `start.bat` and `stop.bat` at the repo root (CRLF via `.gitattributes`) call `node scripts/launch.mjs start|stop`. The same commands are `pnpm start` and `pnpm stop`.
- `scripts/launch.mjs`:
  - **start:**
    1. Checks `.env`, the tools on PATH, that Docker is running, and that ports 3000/4000/8000 are free.
    2. In Colab mode, checks `<COLAB_AI_URL>/health` (it asks before going on if the check fails) and requires `AI_SERVICE_TOKEN`.
    3. Runs `docker compose up -d --wait db`, then `pnpm db:migrate`, plus `pnpm db:migrate:ai` in local mode.
    4. Opens one titled `CaseGuard <service>` window per service and opens the browser once :3000 answers.
  - **Overrides:** Colab mode overrides `AI_SERVICE_URL` in the api's environment only; the api lets real env vars beat `.env` (`apps/api/src/config/env.ts`). Local mode rewrites `@localhost` to `@127.0.0.1` in `AI_DATABASE_URL` for the AI service.
  - Each window runs `launch.mjs run <service>`, which writes its PID to `.launch/<service>.pid` (git-ignored) and runs the pnpm command as a child. Windows 11 opens `start` windows as Windows Terminal tabs, and those can't be found by title, so stop goes by PID.
  - **stop:** runs `taskkill /T` on each recorded PID, so the whole tree goes: pnpm, tsx watch, next, uvicorn's reloader. Then it kills any listener still on 3000/4000/8000, then `docker compose stop db`. The container and its volume are kept.
  - A real `COLAB_AI_URL` env var beats `.env`, the same rule the api follows.
- `scripts/launch.test.mjs` (`node --test`) covers the `.env` parser, URL normalisation, the localhost rewrite and the netstat parsing.
- `.env.example` gains `COLAB_AI_URL=`. GUIDE.md §3 and local-setup's Colab steps are updated.

## Verification
- `node --test scripts/launch.test.mjs` passes 4/4.
- Guard paths checked: Docker down, unknown command, stop with nothing running, an invalid `COLAB_AI_URL`, and a dead link (prompts, and N exits 1).
- Local mode end to end (Windows 11, Docker Desktop): the db is healthy, both migrations run, and the three tabs come up. web answers 307 to /login, and api and ai answer 200 on /health; the browser opens. Stop takes the CaseGuard node/python processes from 11 to 0, frees the ports, removes the PID files and stops the db.
- Colab mode against a stub `/health` server: only the api and web tabs start, and :8000 stays free. Stop is clean.
- **Colab mode against the real notebook** (2026-12-01, `staging`, T4, trycloudflare tunnel):
  - The launcher's health check passed, and only the api and web tabs started.
  - The api's `GET /api/v1/ready` returned `{"database":"up","ai":"up"}`, so the api reached Colab with the token through the overridden `AI_SERVICE_URL`.
  - A research question sent straight through the tunnel ("What is the punishment under s. 302 PPC?") came back with a cited answer (HTTP 200, 82 s).
  - Without the token, the tunnel answers 401.
