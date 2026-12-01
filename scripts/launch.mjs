#!/usr/bin/env node
// One-click start and stop for local development on Windows (start.bat / stop.bat).
//
//   node scripts/launch.mjs start   # db (Docker) → migrations → api + web (+ ai) windows → browser
//   node scripts/launch.mjs stop    # close those windows, free the ports, stop the db container
//   node scripts/launch.mjs run api # (used by start) one service in its window, PID in .launch/
//
// With COLAB_AI_URL set in .env (the trycloudflare link that notebooks/colab-ai-service.ipynb
// prints), the AI service is not started locally: the api is pointed at Colab instead, through
// its environment, so .env's AI_SERVICE_URL is left as it is. One-time setup is not done here;
// run `pnpm setup` (and `pnpm data:pull` for the corpus) first. See GUIDE.md, "Quick start".

import { spawn, spawnSync } from "node:child_process";
import { existsSync, mkdirSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import net from "node:net";
import { dirname, join } from "node:path";
import { createInterface } from "node:readline/promises";
import { fileURLToPath, pathToFileURL } from "node:url";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
const TITLE = "CaseGuard";
const WEB_URL = "http://localhost:3000";
const PORTS = { web: 3000, api: 4000, ai: 8000 };
const COMMANDS = { web: "pnpm dev:web", api: "pnpm dev:api", ai: "pnpm dev:ai" };
// One <service>.pid per running window. Windows Terminal owns the tabs, so window titles
// can't be used to find them again; the wrapper's PID (and its process tree) can.
const PIDS = join(ROOT, ".launch");

// ── pure helpers (tested in launch.test.mjs) ─────────────────────────────────────────────────

/** KEY=VALUE lines of a .env file. Comments, blank lines and inline ` # …` are skipped. */
export function parseEnv(source) {
  const out = {};
  for (const raw of source.split(/\r?\n/)) {
    const line = raw.trim();
    if (!line || line.startsWith("#")) continue;
    const eq = line.indexOf("=");
    if (eq < 1) continue;
    const key = line.slice(0, eq).trim();
    let value = line.slice(eq + 1).trim();
    const quoted = value.match(/^(["'])(.*)\1$/);
    if (quoted) value = quoted[2];
    else value = value.replace(/\s+#.*$/, "").trim();
    out[key] = value;
  }
  return out;
}

/** The Colab link as the api expects it: http(s), no trailing slash. Empty → null. */
export function colabUrl(value) {
  const url = (value ?? "").trim().replace(/\/+$/, "");
  if (!url) return null;
  if (!/^https?:\/\/[^\s/]+/i.test(url)) {
    throw new Error(`COLAB_AI_URL must start with http:// or https:// (got "${url}")`);
  }
  return url;
}

/** Python hangs on `localhost` here (IPv6 first), so the AI service gets 127.0.0.1. */
export function ipv4Localhost(url) {
  return url ? url.replace(/@localhost(?=[:/])/, "@127.0.0.1") : url;
}

/** PIDs listening on `port`, from `netstat -ano` output. */
export function listeningPids(netstatOutput, port) {
  const pids = new Set();
  for (const line of netstatOutput.split(/\r?\n/)) {
    const cols = line.trim().split(/\s+/);
    if (cols[0] !== "TCP" || cols[3] !== "LISTENING") continue;
    if (!cols[1].endsWith(`:${port}`)) continue;
    const pid = Number(cols[4]);
    if (pid > 4) pids.add(pid);
  }
  return [...pids];
}

// ── side effects ─────────────────────────────────────────────────────────────────────────────

const say = (msg) => console.log(`[caseguard] ${msg}`);

function fail(msg) {
  console.error(`\n[caseguard] ${msg}\n`);
  process.exit(1);
}

function run(command, env = process.env) {
  say(`> ${command}`);
  const r = spawnSync(command, { cwd: ROOT, env, stdio: "inherit", shell: true });
  if (r.status !== 0) fail(`"${command}" failed (exit ${r.status}).`);
}

function has(command) {
  return spawnSync(`where ${command}`, { shell: true, stdio: "ignore" }).status === 0;
}

function portTaken(port) {
  return new Promise((resolve) => {
    const socket = net.connect({ port, host: "localhost" });
    socket.setTimeout(1000);
    socket.once("connect", () => {
      socket.destroy();
      resolve(true);
    });
    socket.once("timeout", () => {
      socket.destroy();
      resolve(false);
    });
    socket.once("error", () => resolve(false));
  });
}

async function waitFor(url, seconds) {
  const until = Date.now() + seconds * 1000;
  while (Date.now() < until) {
    try {
      await fetch(url, { redirect: "manual", signal: AbortSignal.timeout(10_000) });
      return true;
    } catch {
      await new Promise((r) => setTimeout(r, 2000));
    }
  }
  return false;
}

/** A new console window (a tab, under Windows Terminal) running `service` through `run`. */
function openWindow(service, env) {
  spawn(`start "${TITLE} ${service}" cmd /c node scripts/launch.mjs run ${service}`, {
    cwd: ROOT,
    env,
    shell: true,
    detached: true,
    stdio: "ignore",
  }).unref();
  say(`opened window "${TITLE} ${service}" (${COMMANDS[service]})`);
}

/** Inside that window: record our PID, run the service, and keep the window open on a crash. */
function runService(service) {
  const command = COMMANDS[service];
  if (!command) fail(`Unknown service "${service}".`);
  process.title = `${TITLE} ${service}`;
  mkdirSync(PIDS, { recursive: true });
  const pidFile = join(PIDS, `${service}.pid`);
  writeFileSync(pidFile, String(process.pid));
  const child = spawn(command, { cwd: ROOT, stdio: "inherit", shell: true });
  child.on("exit", async (code) => {
    rmSync(pidFile, { force: true });
    if (code) {
      console.error(`\n[caseguard] ${service} exited with code ${code}.`);
      await ask("Press Enter to close this window. ");
    }
    process.exit(code ?? 0);
  });
}

async function ask(question) {
  const rl = createInterface({ input: process.stdin, output: process.stdout });
  const answer = await rl.question(question);
  rl.close();
  return /^y(es)?$/i.test(answer.trim());
}

async function start() {
  const envPath = join(ROOT, ".env");
  if (!existsSync(envPath)) fail("No .env yet. Run `pnpm setup` once, then fill in .env.");
  const dotenv = parseEnv(readFileSync(envPath, "utf8"));

  let colab;
  try {
    colab = colabUrl(process.env.COLAB_AI_URL ?? dotenv.COLAB_AI_URL);
  } catch (e) {
    fail(e.message);
  }

  for (const tool of colab ? ["node", "pnpm", "docker"] : ["node", "pnpm", "uv", "docker"]) {
    if (!has(tool)) fail(`"${tool}" is not on PATH. See docs/engineering/local-setup.md.`);
  }
  if (spawnSync("docker info", { shell: true, stdio: "ignore" }).status !== 0) {
    fail("Docker is not running. Start Docker Desktop and try again.");
  }

  const needed = colab ? ["web", "api"] : ["web", "api", "ai"];
  for (const name of needed) {
    if (await portTaken(PORTS[name])) {
      fail(`Port ${PORTS[name]} (${name}) is already in use. Run stop.bat first.`);
    }
  }

  const env = { ...process.env };
  if (colab) {
    if (!dotenv.AI_SERVICE_TOKEN) {
      fail("COLAB_AI_URL is set but AI_SERVICE_TOKEN is empty. Use the notebook's secret.");
    }
    say(`Colab mode: checking ${colab}/health ...`);
    let healthy = false;
    try {
      healthy = (await fetch(`${colab}/health`, { signal: AbortSignal.timeout(10_000) })).ok;
    } catch {
      healthy = false;
    }
    if (!healthy) {
      say("The Colab AI service did not answer. Is the notebook still running (step 10/11)?");
      say("The link changes every time the notebook runs.");
      if (!(await ask("Start anyway? [y/N] "))) process.exit(1);
    }
    env.AI_SERVICE_URL = colab;
  }

  run("docker compose up -d --wait db");
  run("pnpm db:migrate");
  if (!colab) {
    env.AI_DATABASE_URL = ipv4Localhost(env.AI_DATABASE_URL ?? dotenv.AI_DATABASE_URL);
    run("pnpm db:migrate:ai", env);
  }

  for (const service of needed.toReversed()) openWindow(service, env);

  say(`waiting for ${WEB_URL} (the first compile can take a minute) ...`);
  if (await waitFor(WEB_URL, 300)) {
    spawn(`start "" ${WEB_URL}`, { shell: true, detached: true, stdio: "ignore" }).unref();
  } else {
    say(`${WEB_URL} is not up yet; check the "${TITLE} web" window.`);
  }

  console.log(`
  CaseGuard is running.
    web  ${WEB_URL}
    api  http://localhost:${PORTS.api}/api/v1
    ai   ${colab ?? `http://localhost:${PORTS.ai}`}${colab ? "   (Colab)" : ""}
  Logs are in the "${TITLE} …" windows. Run stop.bat to stop everything.
`);
}

function stop() {
  say("closing the CaseGuard windows ...");
  const files = existsSync(PIDS) ? readdirSync(PIDS).filter((f) => f.endsWith(".pid")) : [];
  for (const file of files) {
    const pid = Number(readFileSync(join(PIDS, file), "utf8"));
    if (pid > 4) spawnSync(`taskkill /PID ${pid} /T /F`, { shell: true, stdio: "ignore" });
    rmSync(join(PIDS, file), { force: true });
  }

  const netstat = spawnSync("netstat -ano", { shell: true, encoding: "utf8" }).stdout ?? "";
  for (const [name, port] of Object.entries(PORTS)) {
    for (const pid of listeningPids(netstat, port)) {
      say(`port ${port} (${name}) still held by PID ${pid}; stopping it`);
      spawnSync(`taskkill /PID ${pid} /T /F`, { shell: true, stdio: "ignore" });
    }
  }

  if (spawnSync("docker info", { shell: true, stdio: "ignore" }).status === 0) {
    run("docker compose stop db");
  } else {
    say("Docker is not running, so there is no database container to stop.");
  }
  say("stopped.");
}

const isMain = process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href;
if (isMain) {
  const command = process.argv[2];
  if (command === "start") await start();
  else if (command === "stop") stop();
  else if (command === "run") runService(process.argv[3]);
  else fail("Usage: node scripts/launch.mjs start|stop");
}
