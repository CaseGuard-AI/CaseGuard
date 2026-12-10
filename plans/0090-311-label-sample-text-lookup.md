> **Status:** In progress · **Issue:** #311 · **PR:** –

# #311: load local judgment text in the blind labeling helper

## Context

The interactive helper displayed a placeholder when no `--text-dir` was supplied, even though the
local collector partitions include judgment text. The sample's `collector_id` matches the `id`
field in the partition JSONL records.

## Approach

1. Index only the sample's document and collector IDs from local partition JSONL files, retaining
   file offsets so the helper reads matching judgment text on demand.
2. Keep `--text-dir` as an additional lookup source for text files named by document or collector
   ID.
3. Show the official URL as a clickable terminal link when local text is unavailable.
4. Document the default command and local corpus location.

## Validation

- Confirmed local full-text coverage for all 200 sample rows.
- `uv run --directory services/ai pytest -q tests/test_label_sample_cli.py` — passed (5 tests).
- Ruff check and format check for the helper and focused tests — passed.
- Pylance syntax validation — no syntax errors in the helper or tests.
- Interactive smoke test — found text for 200/200 rows, accepted the reviewer-name prompt, and
  exited without creating a labeled CSV.
