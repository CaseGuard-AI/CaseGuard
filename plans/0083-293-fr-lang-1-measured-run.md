> **Status:** Done · **Issue:** [#293](https://github.com/CaseGuard-AI/CaseGuard/issues/293) · **PR:** docs PR (this one)

# #293: FR-LANG-1 measured run on every Urdu / Roman-Urdu phrasing

## Context
The first FR-LANG-1 run (2026-11-29) covered 3 of the 7 dev rows that have phrasings, and Roman Urdu failed 2 of them (#292). With #292 fixed (PR #302), this run covers all 15 rows that have phrasings, 7 dev and 8 held-out, in en, ur and roman_ur.

## Setup
- **Colab:** T4, driven through Playwright. Steps 1–7 of `notebooks/colab-ai-service.ipynb`, then eval cells.
- **Data and code:** `dumps/2026-11-28-4` (56,658 docs, 60,769 chunks). The code is `17b866b`, identical in `services/ai` and `eval/testset` to staging `6c47161`.
- **Model and pipeline:** B2, generation and judge on NIM `nvidia/nemotron-3.5-super-vl-120b-a12b`.
- **Rows:**
  - Dev: `--ids dev-008,dev-017,dev-019,dev-026,dev-040,dev-049,dev-052`.
  - Held-out: `--heldout --ids heldout-002,009,010,014,018,021,030,031`. The runner checked `FROZEN.sha256`. The held-out set was run, not tuned on.
- **Rule for NIM flakes:** a row that fails with "empty answer (the model used its whole budget reasoning)" is rerun once with `--ids`. Both the first result and the rerun are reported.

## Results
See the work log entry of 2026-11-30 for the tables. In short:
- **English:** 15/15.
- **Dev:** ur 7/7 and roman_ur 7/7, after one ur flake rerun.
- **Held-out:** roman_ur 7/8 after one flake rerun, and ur 6/8.
- **The one retrieval gap is `heldout-031` (SRA s.42) in both Urdu phrasings.** The translations are correct, but the gold section doesn't reach the context. Follow-up: #303.
- **`heldout-030` in Urdu script:** the gold section was in context and the model cited nothing, so it's a generation miss.
