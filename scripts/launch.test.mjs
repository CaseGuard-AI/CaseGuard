// node --test scripts/launch.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";

import { colabUrl, ipv4Localhost, listeningPids, parseEnv } from "./launch.mjs";

test("parseEnv skips comments and strips inline comments and quotes", () => {
  const env = parseEnv(
    [
      "# a comment",
      "",
      "A=1",
      "B=two   # inline",
      'C="quoted # kept"',
      "EMPTY=",
      "URL=https://x.trycloudflare.com/",
      "not a line",
    ].join("\r\n"),
  );
  assert.deepEqual(env, {
    A: "1",
    B: "two",
    C: "quoted # kept",
    EMPTY: "",
    URL: "https://x.trycloudflare.com/",
  });
});

test("colabUrl trims, drops trailing slashes and rejects non-URLs", () => {
  assert.equal(colabUrl(""), null);
  assert.equal(colabUrl(undefined), null);
  assert.equal(colabUrl(" https://a-b.trycloudflare.com// "), "https://a-b.trycloudflare.com");
  assert.throws(() => colabUrl("a-b.trycloudflare.com"), /must start with/);
});

test("ipv4Localhost rewrites only the host", () => {
  assert.equal(
    ipv4Localhost("postgresql+psycopg://user@localhost:5433/caseguard"),
    "postgresql+psycopg://user@127.0.0.1:5433/caseguard",
  );
  assert.equal(ipv4Localhost("postgresql://user@db:5432/x"), "postgresql://user@db:5432/x");
  assert.equal(ipv4Localhost(undefined), undefined);
});

test("listeningPids reads IPv4 and IPv6 listeners on the exact port", () => {
  const out = [
    "  Proto  Local Address          Foreign Address        State           PID",
    "  TCP    0.0.0.0:3000           0.0.0.0:0              LISTENING       1234",
    "  TCP    [::]:3000              [::]:0                 LISTENING       1234",
    "  TCP    127.0.0.1:30000        0.0.0.0:0              LISTENING       999",
    "  TCP    127.0.0.1:4000         127.0.0.1:5000         ESTABLISHED     55",
    "  TCP    [::1]:4000             [::]:0                 LISTENING       4321",
  ].join("\r\n");
  assert.deepEqual(listeningPids(out, 3000), [1234]);
  assert.deepEqual(listeningPids(out, 4000), [4321]);
  assert.deepEqual(listeningPids(out, 8000), []);
});
