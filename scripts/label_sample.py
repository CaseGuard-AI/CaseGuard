#!/usr/bin/env python3
"""Blind hand-labelling of the area-of-law review sample (#311, case-taxonomy.md section 6.1).

Reads eval/area-review/sample-v1.csv and keeps a working copy in
eval/area-review/sample-v1-labelled.csv, saved after every row. The classifier's columns
(predicted_area, predicted_subcategory, confidence, reason, evidence) stay in the file, because the
scorer needs them, but this script never prints them. Judgment text is loaded by collector_id from
the local partition JSONL files when available; --text-dir adds .txt files as another source.

Run from the repo root:
    uv run --project services/ai --with pyyaml python scripts/label_sample.py
    uv run --project services/ai --with pyyaml python scripts/label_sample.py --text-dir <folder>

At the area prompt: a number or an area id, `m` = show more text, `b` = go back and redo the
previous row, `q` = quit (progress is already saved).
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

try:
    from caseguard_ai.taxonomy.review import GOLD_COLUMNS, SAMPLE_COLUMNS
    from caseguard_ai.taxonomy.rules import UNCLASSIFIED
except ImportError:
    sys.exit(
        "Cannot import caseguard_ai. Run from the repo root with:\n"
        "  uv run --project services/ai --with pyyaml python scripts/label_sample.py"
    )
try:
    import yaml
except ImportError:
    sys.exit("PyYAML is missing. Add `--with pyyaml` to the uv run command.")

REPO = Path(__file__).resolve().parents[1]
SOURCE = REPO / "eval/area-review/sample-v1.csv"
WORKING = REPO / "eval/area-review/sample-v1-labelled.csv"
TAXONOMY = REPO / "packages/contracts/taxonomy/case-taxonomy.v1.yaml"
LOCAL_PARTITIONS = REPO / "services/collector/data/partitions"

# Never printed. They stay in the file for the scorer.
HIDDEN = ("predicted_area", "predicted_subcategory", "confidence", "reason", "evidence")
FIELDNAMES = [*SAMPLE_COLUMNS, *GOLD_COLUMNS]

SECTION_RE = re.compile(r"\b(?:ss?\.|sections?)\s*\d+[-A-Za-z]*(?:\(\w+\))*[^.;\n]{0,50}", re.I)
TextReference = tuple[Path, int | None]


# ── taxonomy ──────────────────────────────────────────────────────────────────
def load_areas() -> list[dict]:
    data = yaml.safe_load(TAXONOMY.read_text(encoding="utf-8"))
    areas = data["areas"]
    order = {"criminal": 0, "civil": 1}
    areas = sorted(areas, key=lambda a: (order.get(a["branch"], 2), 0))  # stable: keeps file order
    if not any(a["id"] == UNCLASSIFIED for a in areas):
        sys.exit(f"'{UNCLASSIFIED}' is not an area in {TAXONOMY.name}")
    return areas


# ── files ─────────────────────────────────────────────────────────────────────
def read_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        missing = [c for c in SAMPLE_COLUMNS if c not in (reader.fieldnames or [])]
        if missing:
            sys.exit(f"{path.name} is missing columns: {', '.join(missing)}")
        return list(reader)


def save(rows: list[dict[str, str]]) -> None:
    tmp = WORKING.with_suffix(".csv.tmp")
    with tmp.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDNAMES)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in FIELDNAMES})
    try:
        os.replace(tmp, WORKING)  # atomic: a crash never leaves a half-written file
    except PermissionError:
        sys.exit(
            f"Cannot write {WORKING.name}. Close it in Excel and run again (nothing was lost)."
        )


def load_working() -> list[dict[str, str]]:
    source = read_rows(SOURCE)
    if not WORKING.exists():
        for r in source:
            for g in GOLD_COLUMNS:
                r[g] = ""
        return source
    work = read_rows(WORKING)
    if [r["document_id"] for r in work] != [r["document_id"] for r in source]:
        sys.exit(
            f"{WORKING.name} doesn't match {SOURCE.name} (different rows). Move it aside to start over."
        )
    return work


# ── text lookup ───────────────────────────────────────────────────────────────
def index_texts(folder: Path | None, wanted_ids: set[str]) -> dict[str, TextReference]:
    index: dict[str, TextReference] = {}
    if folder:
        for path in folder.rglob("*.txt"):
            if path.stem in wanted_ids:
                index.setdefault(path.stem, (path, None))

    if LOCAL_PARTITIONS.is_dir():
        for path in sorted(LOCAL_PARTITIONS.glob("*/documents/*.jsonl")):
            with path.open(encoding="utf-8") as source:
                while True:
                    offset = source.tell()
                    line = source.readline()
                    if not line:
                        break
                    record = json.loads(line)
                    record_id = str(record.get("id") or "")
                    full_text = record.get("full_text")
                    if record_id in wanted_ids and isinstance(full_text, str) and full_text.strip():
                        index.setdefault(record_id, (path, offset))

    return index


def read_text(row: dict[str, str], index: dict[str, TextReference]) -> str | None:
    for key in (row.get("document_id", ""), row.get("collector_id", "")):
        reference = index.get(key)
        if reference:
            path, offset = reference
            if offset is None:
                text = path.read_text(encoding="utf-8", errors="replace")
            else:
                with path.open(encoding="utf-8") as source:
                    source.seek(offset)
                    record = json.loads(source.readline())
                text = record.get("full_text")
                if not isinstance(text, str) or not text.strip():
                    continue
            return re.sub(r"\s+", " ", text).strip()
    return None


def clickable_url(url: str) -> str:
    if any(ord(char) < 32 for char in url):
        return url or "(not available)"
    try:
        parts = urlsplit(url)
    except ValueError:
        return url or "(not available)"
    if parts.scheme not in {"http", "https"} or not parts.netloc:
        return url or "(not available)"
    return f"\x1b]8;;{url}\x1b\\{url}\x1b]8;;\x1b\\"


# ── display ───────────────────────────────────────────────────────────────────
def show(
    row: dict[str, str], pos: int, total: int, done: int, text: str | None, chars: int
) -> None:
    print("\n" + "=" * 78)
    print(f"Row {pos + 1}/{total}   ({done} labelled)")
    print("=" * 78)
    for col in SAMPLE_COLUMNS:
        if col in HIDDEN:
            continue
        print(f"{col:>14}: {row.get(col, '')}")
    if (row.get("headnote_only") or "").strip().lower() in ("1", "true", "yes", "y"):
        print("\n  (head-note only: there may be little text to go on)")
    if text is None:
        url = clickable_url(row.get("official_url", ""))
        print(f"\nNo local judgment text found. Open the official judgment: {url}")
        return
    mentions = list(dict.fromkeys(m.group(0).strip() for m in SECTION_RE.finditer(text)))
    print("\nSections mentioned (simple pattern, may miss some):")
    print("\n".join(f"  - {m}" for m in mentions[:15]) if mentions else "  (none found)")
    print(f"\nText (first {min(chars, len(text))} of {len(text)} characters):\n")
    print(text[:chars])


def menu(areas: list[dict]) -> None:
    print("\nAreas:")
    branch = None
    for i, a in enumerate(areas, 1):
        if a["branch"] != branch:
            branch = a["branch"]
            print(f"  -- {branch or 'cross-cutting'} --")
        print(f"  {i:>2}. {a['id']}")


def pick(answer: str, options: list[str]) -> str | None:
    answer = answer.strip()
    if answer.isdigit() and 1 <= int(answer) <= len(options):
        return options[int(answer) - 1]
    return answer if answer in options else None


# ── main ──────────────────────────────────────────────────────────────────────
def main() -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument(
        "--text-dir",
        type=Path,
        help="additional folder of .txt files named by document_id or collector_id",
    )
    ap.add_argument(
        "--chars", type=int, default=1200, help="characters of text to show (default 1200)"
    )
    args = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # Urdu text on Windows terminals

    areas = load_areas()
    ids = [a["id"] for a in areas]
    by_id = {a["id"]: a for a in areas}
    rows = load_working()
    wanted_ids = {
        identifier
        for row in rows
        for identifier in (row.get("document_id", ""), row.get("collector_id", ""))
        if identifier
    }
    texts = index_texts(args.text_dir, wanted_ids)
    text_rows = sum(
        bool(texts.get(r.get("document_id", "")) or texts.get(r.get("collector_id", "")))
        for r in rows
    )
    print(f"Local judgment text available for {text_rows}/{len(rows)} rows.")

    # Reviewer name, once.
    previous = next((r["reviewer"] for r in reversed(rows) if r.get("reviewer")), "")
    prompt = f"Reviewer name [{previous}]: " if previous else "Reviewer name: "
    reviewer = ""
    while not reviewer:
        reviewer = input(prompt).strip() or previous

    def is_done(r: dict[str, str]) -> bool:
        return bool((r.get("gold_area") or "").strip())

    bad = [r["document_id"] for r in rows if is_done(r) and r["gold_area"].strip() not in by_id]
    if bad:
        print(
            f"Warning: {len(bad)} existing gold_area values are not valid area ids; clearing them."
        )
        for r in rows:
            if r["document_id"] in bad:
                for g in GOLD_COLUMNS:
                    r[g] = ""
        save(rows)

    i = next((n for n, r in enumerate(rows) if not is_done(r)), len(rows))
    if i == len(rows):
        print("Every row is labelled. Run the scorer.")
        return
    print(f"Resuming at row {i + 1} of {len(rows)}.")

    chars = args.chars
    while i < len(rows):
        row = rows[i]
        done = sum(is_done(r) for r in rows)
        text = read_text(row, texts) if texts else None
        show(row, i, len(rows), done, text, chars)
        menu(areas)

        while True:
            ans = input("\ngold_area (number/id, m=more text, b=back, q=quit): ").strip()
            if ans == "q":
                if done:
                    print(f"Saved. {done} of {len(rows)} labelled. Run the same command to resume.")
                else:
                    print("No labels entered; nothing to save. Run the same command to start.")
                return
            if ans == "b":
                if i == 0:
                    print("Already at the first row.")
                    continue
                i -= 1
                for g in GOLD_COLUMNS:
                    rows[i][g] = ""
                save(rows)
                break
            if ans == "m":
                chars += 1500
                show(row, i, len(rows), done, text, chars)
                menu(areas)
                continue
            area = pick(ans, ids)
            if area is None:
                print(f"Not a valid area. Use a number 1-{len(ids)} or an exact id.")
                continue

            sub = ""
            subs = by_id[area].get("subcategories") or []
            if area != UNCLASSIFIED and subs:
                print(f"\nSub-categories of {area}:")
                for n, s in enumerate(subs, 1):
                    print(f"  {n}. {s}")
                while True:
                    s_ans = input("gold_subcategory (number/id, Enter to skip): ").strip()
                    if not s_ans:
                        break
                    sub = pick(s_ans, subs) or ""
                    if sub:
                        break
                    print(f"Not a sub-category of {area}.")
            notes = input("notes (Enter to skip): ").strip()

            row["gold_area"], row["gold_subcategory"] = area, sub
            row["reviewer"], row["notes"] = reviewer, notes
            save(rows)  # after every single row
            print(f"Saved: {area}" + (f" / {sub}" if sub else ""))
            i += 1
            break

    print(f"\nAll {len(rows)} rows labelled. Run the scorer (command below).")


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print("\nStopped. Everything up to the last completed row is saved.")
