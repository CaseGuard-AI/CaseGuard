> **Status:** Done · **Issue:** #313 · **PR:** #333

# #313: native review of Urdu evaluation questions

## Context

The supplied development-set export contains revised Urdu and Roman-Urdu phrasings for some
questions and omits the native-review flag from all translated rows. The frozen held-out set must
remain unchanged; the eight held-out review verdicts belong in the issue discussion.

## Approach

1. Apply only the supplied Urdu/Roman-Urdu fields to matching dev rows and mark all supplied
   translated rows as reviewed.
2. Leave `eval/testset/heldout.jsonl` and its freeze hash untouched.
3. Validate the dev set with the documented testset checker.
4. Record the held-out verdicts on the issue and preserve the frozen split.

## Validation

- `pnpm eval:testset -- check` — passed; the frozen held-out hash matches. The existing warning
  about the eight planned as-of questions remains unrelated.
- `uv run --directory services/ai pytest -q tests/test_eval_testset.py` — passed (15 tests).
- `uv run --directory services/ai ruff check .` — passed.
- `uv run --directory services/ai ruff format --check .` — passed.
- Full AI pytest suite — started but was stopped at 46% after running for over seven minutes;
  no failures had been reported before it was stopped. CI's AI ruff, mypy and pytest job passed.
- All required PR checks passed; PR #333 was squash-merged to `staging`.
- All 17 translated dev rows have `needs_native_review: false`.
- No changes to `heldout.jsonl` or `FROZEN.sha256`.
- Posted the held-out verdicts on #313. The user confirmed that the native reviewer approved all
  eight verdicts, including the suggested precision improvement for heldout-010.
