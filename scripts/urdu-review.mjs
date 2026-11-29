#!/usr/bin/env node
// The Urdu review sheet for #105 (FR-I18N-2, FR-LANG-2).
//
//   node scripts/urdu-review.mjs export   writes docs/engineering/urdu-review/ur-review.csv
//   node scripts/urdu-review.mjs apply    copies the filled `urdu_corrected` column into
//                                         apps/web/messages/ur.json
//
// The CSV is UTF-8 with a BOM, so Excel and Google Sheets show the Urdu correctly. Rows are
// sorted with the legal and trust wording first. `apply` only touches keys whose corrected
// cell is non-empty. It refuses a row whose {placeholders} differ from the English string,
// or a key that ur.json doesn't have. Rows under `services/ai:` are strings in the AI service.
// They are listed for the reviewer, and the fix for them is made by hand in that file.
import { readFileSync, writeFileSync, mkdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const EN = join(root, "apps/web/messages/en.json");
const UR = join(root, "apps/web/messages/ur.json");
const CSV = join(root, "docs/engineering/urdu-review/ur-review.csv");
const COLUMNS = ["priority", "key", "english", "urdu_current", "urdu_corrected", "notes"];

// 1 = the legal and trust wording a lawyer reads to judge an answer; 2 = the working screens;
// 3 = navigation, account and chrome.
const PRIORITY = {
  Trust: 1,
  Linter: 1,
  Research: 1,
  Precedents: 2,
  Drafting: 2,
  Cases: 2,
  Documents: 2,
};

// Urdu strings outside ur.json. Keep in step with services/ai/src/caseguard_ai/research/answer.py.
const AI_STRINGS = [
  {
    key: "services/ai:research/answer.py:AS_OF_NOTES.ur",
    english:
      "Law as of {d}: judgments decided after this date were left out. Statute sections with a recorded history are quoted as they stood on that date; other statute text is the current version. Each citation says which.",
    file: "services/ai/src/caseguard_ai/research/answer.py",
    pattern: /"ur": \(\n((?:\s+".*"\n)+)\s+\)/,
  },
  {
    key: "services/ai:research/answer.py:AS_OF_NOTES.roman_ur",
    english: "(same as above, in Roman Urdu)",
    file: "services/ai/src/caseguard_ai/research/answer.py",
    pattern: /"roman_ur": \(\n((?:\s+".*"\n)+)\s+\)/,
  },
];

function flatten(obj, prefix = "", out = {}) {
  for (const [k, v] of Object.entries(obj)) {
    const key = prefix ? `${prefix}.${k}` : k;
    if (v && typeof v === "object" && !Array.isArray(v)) flatten(v, key, out);
    else out[key] = String(v);
  }
  return out;
}

function placeholders(s) {
  // Argument names only: `{count}` or `{count, plural, ...}`, not the text inside a plural branch.
  return [...new Set([...s.matchAll(/\{\s*([A-Za-z0-9_]+)\s*[,}]/g)].map((m) => m[1]))].sort().join(",");
}

function csvCell(v) {
  const s = String(v ?? "");
  return /[",\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
}

function parseCsv(text) {
  const rows = [];
  let row = [];
  let cell = "";
  let quoted = false;
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (quoted) {
      if (c === '"' && text[i + 1] === '"') {
        cell += '"';
        i++;
      } else if (c === '"') quoted = false;
      else cell += c;
    } else if (c === '"') quoted = true;
    else if (c === ",") {
      row.push(cell);
      cell = "";
    } else if (c === "\n" || c === "\r") {
      if (c === "\r" && text[i + 1] === "\n") i++;
      row.push(cell);
      rows.push(row);
      row = [];
      cell = "";
    } else cell += c;
  }
  if (cell || row.length) {
    row.push(cell);
    rows.push(row);
  }
  return rows.filter((r) => r.some((c) => c !== ""));
}

function exportSheet() {
  const en = flatten(JSON.parse(readFileSync(EN, "utf8")));
  const ur = flatten(JSON.parse(readFileSync(UR, "utf8")));
  const rows = Object.keys(en).map((key) => {
    const ns = key.split(".")[0];
    const ph = placeholders(en[key]);
    return {
      priority: PRIORITY[ns] ?? 3,
      key,
      english: en[key],
      urdu_current: ur[key] ?? "",
      urdu_corrected: "",
      notes: ph ? `keep {${ph.split(",").join("}, {")}} as is` : "",
    };
  });
  for (const s of AI_STRINGS) {
    const m = readFileSync(join(root, s.file), "utf8").match(s.pattern);
    const current = m ? [...m[1].matchAll(/"(.*)"/g)].map((x) => x[1]).join("") : "";
    rows.push({
      priority: 1,
      key: s.key,
      english: s.english,
      urdu_current: current,
      urdu_corrected: "",
      notes: "AI service string (shown above an as-of answer); keep {d} as is",
    });
  }
  rows.sort((a, b) => a.priority - b.priority || a.key.localeCompare(b.key));
  const lines = [COLUMNS.join(","), ...rows.map((r) => COLUMNS.map((c) => csvCell(r[c])).join(","))];
  mkdirSync(dirname(CSV), { recursive: true });
  writeFileSync(CSV, "﻿" + lines.join("\n") + "\n", "utf8");
  const byP = rows.reduce((acc, r) => ((acc[r.priority] = (acc[r.priority] ?? 0) + 1), acc), {});
  console.log(`wrote ${rows.length} rows to ${CSV} (priority 1: ${byP[1]}, 2: ${byP[2]}, 3: ${byP[3]})`);
}

function setPath(obj, key, value) {
  const parts = key.split(".");
  let o = obj;
  for (const p of parts.slice(0, -1)) o = o[p];
  o[parts.at(-1)] = value;
}

function applySheet() {
  const en = flatten(JSON.parse(readFileSync(EN, "utf8")));
  const urTree = JSON.parse(readFileSync(UR, "utf8"));
  const ur = flatten(urTree);
  const [header, ...rows] = parseCsv(readFileSync(CSV, "utf8").replace(/^﻿/, ""));
  const col = Object.fromEntries(header.map((h, i) => [h.trim(), i]));
  for (const c of ["key", "urdu_corrected"]) {
    if (!(c in col)) throw new Error(`the sheet has no "${c}" column`);
  }
  const problems = [];
  const changes = [];
  const manual = [];
  for (const r of rows) {
    const key = r[col.key]?.trim();
    const fixed = r[col.urdu_corrected]?.trim();
    if (!key || !fixed) continue;
    if (key.startsWith("services/ai:")) {
      manual.push(key);
      continue;
    }
    if (!(key in ur)) {
      problems.push(`${key}: not in ur.json`);
      continue;
    }
    if (placeholders(fixed) !== placeholders(en[key])) {
      problems.push(`${key}: placeholders {${placeholders(fixed)}} differ from English {${placeholders(en[key])}}`);
      continue;
    }
    if (fixed !== ur[key]) changes.push([key, fixed]);
  }
  if (problems.length) {
    console.error(`nothing applied; fix these rows first:\n  ${problems.join("\n  ")}`);
    process.exit(1);
  }
  for (const [key, value] of changes) setPath(urTree, key, value);
  writeFileSync(UR, JSON.stringify(urTree, null, 2) + "\n", "utf8");
  console.log(`applied ${changes.length} corrections to ${UR}`);
  if (manual.length) console.log(`apply these by hand in services/ai:\n  ${manual.join("\n  ")}`);
}

const cmd = process.argv[2];
if (cmd === "export") exportSheet();
else if (cmd === "apply") applySheet();
else {
  console.error("usage: node scripts/urdu-review.mjs export|apply");
  process.exit(2);
}
