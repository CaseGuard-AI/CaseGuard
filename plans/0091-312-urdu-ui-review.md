> **Status:** In progress · **Issue:** #312 · **PR:** #332

# #312: apply reviewed Urdu UI copy

## Context

The reviewer returned the 679-row Urdu review sheet. It contains 42 corrected web strings and two
AI service strings that the review script deliberately leaves for manual application.

## Approach

1. Validate the returned sheet against the repository export and apply the web corrections with
   `scripts/urdu-review.mjs`.
2. Apply the two reviewed AI service strings in `AS_OF_NOTES`.
3. Test the web locale, UI, and build plus the AI as-of note formatting.
4. Preserve reviewer notes and confirm terms marked uncertain with the native reviewer before
   preparing the PR.

## Validation

- `node scripts/urdu-review.mjs apply` — applied 42 web corrections; both AI service corrections
  were listed for manual application and applied in `AS_OF_NOTES`.
- Confirmed all 42 corrected web strings exactly match the resulting `ur.json`.
- `pnpm --filter ./apps/web run test -- test/i18n.test.ts` — passed (4 tests; passed on retry after
  an initial worker startup timeout while lint was running).
- `pnpm --filter ./apps/web run lint` — passed.
- `pnpm --filter ./apps/web run typecheck` — passed.
- `pnpm --filter ./apps/web run build` — passed.
- `uv run --directory services/ai pytest -q tests/test_as_of_note_localization.py` — passed (2
  tests).
- Ruff check and format check for `answer.py` and the focused AI test — passed.
- The user confirmed that the native reviewer resolved all 13 rows whose notes requested
  confirmation.
- Visual/manual RTL screenshot review has not been performed.
