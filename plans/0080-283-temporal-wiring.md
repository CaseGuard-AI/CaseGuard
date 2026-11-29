> **Status:** Done · **Issue:** [#283](https://github.com/CaseGuard-AI/CaseGuard/issues/283) · **PR:** [#284](https://github.com/CaseGuard-AI/CaseGuard/pull/284)

# #283: temporal wiring (as-of answers and the coverage badge)

## Context
#275 (plan 0077) built the temporal data layer: curated section versions, amendment events and `store.as_of()`. Nothing on the Q&A path called it. `lawAsOf` only filtered judgments by decision date, and the `asOfNote` said statute text was always the current version. PRD §10.4, FR-TEMP-5/6 and FR-RES-11 ask for three things. Answers on a date should quote the law as it stood on that date where a history is recorded. Everywhere else the answer should say honestly what is not known. The UI should mark curated sections with "version history available" and other sections with "current text only; historical versions not recorded".

## Change
- **Contracts first.** `ai.v1` adds an optional `Citation.temporal` (`CitationTemporal`: `status`, `curated`, `historical`, `asOf`, `validFrom`, `validTo`, `coverageFrom`, `amendmentsSince[]` of `TemporalAmendment`, `message`). `api.v1` already `$ref`s the ai.v1 `Citation` (trust shapes are defined once), so it gets the field with no copy and no anchor. The `asOfNote` descriptions are updated, and the types are regenerated.
- **`temporal/lookup.py`** (new). `coverage_for(conn, passages, law_as_of, today=None)` returns a `Coverage` for each statute passage, keyed by chunk id. Judgment and case passages get nothing, and a passage list without statutes runs no query. Each answer runs a fixed number of queries:
  - the code → statute mapping, through `graph.build.statute_ids`, which is factored out of `build_resolver` and is now one query for every code;
  - for statutes outside `CODES`, the curated act's principal document, from `section_versions.source_document_id` (the loader resolves it from the curation file's exact title);
  - every version of the cited sections;
  - every event of the cited sections.

  `store.as_of` is split, so `store.resolve()` decides in memory over rows already read. Section ids are compared without case or dashes. A statute that no curation names is `not_curated`. Without `lawAsOf` the date is today, which supplies the `curated` flag.
- **`research/answer.py`**:
  - `generate()` runs the lookup on the retrieval connection.
  - `as_of_text()` swaps a passage's text for the version text only when the version in force on the date is a historical one. Several chunks of that section become one passage.
  - The prompt heading adds "(text in force on D: version of X to Y)". The model quotes the version, and the existence check verifies the quote against it (FR-RES-10).
  - Every other case keeps the current text: a current version, `before_coverage`, `not_in_force` and `not_curated`. Current text is never called historical (FR-TEMP-6).
  - `Generated.coverage`/`.temporal` carry the blocks. The trace's `models.temporal` lists each lookup (chunk id, act, section, date, status, historical, `validFrom`, amendment keys; no text).
  - `AS_OF_NOTES` (en/ur/roman_ur) no longer says every statute text is the current one.
  - The Urdu path (answer-v2) and `eval/run.py` pass the same blocks.
- **Trust layer** (`trust/verify.py`). `verify_markers`/`verify_citation(..., temporal=None)`:
  - the currency check (§7.1 step 3) becomes `historical`, `current` (in force on the current version) or `unknown`;
  - `amended_since` is added when `amendmentsSince` is not empty;
  - the block is stored in `ai.verifications.checks.temporal`. `research.store` lifts it out on read and returns it as `Citation.temporal`, so the response and `GET /citations/{id}` show the stored value (FR-TRUST-10). No migration is needed: the open JSONB column already holds it.
- **api.** The ai client's zod schema checks the fields the badge reads, and a malformed block is a 503 like any malformed answer. The block is stored with the message's citations and returned unchanged.
- **web.** `TemporalBadge` (in `research/trust-details.tsx`) is shown in the sources list and the source panel:
  - "Version as of {date}" when the quoted text is the historical version in force on `asOf`;
  - "Version history available" for other curated sections, with a note before coverage or when the section was not in force;
  - a muted "Current text only; historical versions not recorded" otherwise;
  - nothing for judgments.

  The keys live under `Trust.temporal` in en and ur. Only logical CSS is used, and dates are formatted in UTC.
- Docs: the services/ai README and `docs/engineering/temporal-curation.md` no longer call the wiring a later issue.

## Tests
- `services/ai/tests/test_temporal_wiring.py` runs end to end on the fake act (`fixtures/temporal/fake_act.yaml`), loaded as a statute with its current text and with its history beside it:
  - s. 3 on 2001-07-01, 2004-12-31, 2005-01-01 and 2012-03-14: the model is shown v1/v2, the quote verifies, and the block, `currency` and `amended_since` are checked;
  - 2012-03-15 and 2020: the current text, `historical` false;
  - quoting today's text on a 2003 date is unverified;
  - s. 4A in force (2010) and repealed (2019): honest in both;
  - before coverage (1999) and not curated (s. 7): honest;
  - no `lawAsOf`: only `curated` is new, judgments carry nothing, the trace keys are unchanged apart from `temporal`, and the citation route returns the same block;
  - the Roman-Urdu path on a date;
  - unit tests: chunk dedupe, no query without statutes, the flag, and storage in checks.
- `apps/api/test/conversations.test.ts`: the block is stored and returned unchanged, it is absent when absent, and a malformed block gives 503.
- `apps/web/test/temporal-badge.test.tsx`: every badge state, current text never labelled as dated, and Urdu.
- Existing tests are unchanged.

## Out of scope
- Real statute histories (#268 waits on them). Until one is curated, every real section is "current text only".
- §10.3 collector record-time snapshots.
- Blocking flags from the history (`repealed`, `superseded_version`). A citation of a section `not_in_force` on the date is honest in its `temporal` block, but this change raises no flag for it.
- `temporal.message` is English only. The web shows its own translated labels, not the message.
- Drafting citations (`drafting/assist.py`) carry no temporal block.

## Verification
- `services/ai`: `uv run pytest`, `ruff check`, `ruff format --check` and `mypy src`.
- `apps/api`: lint, typecheck and test.
- `apps/web`: lint, typecheck, vitest and `next build`.
- Contracts: `pnpm gen:contracts` (no diff afterwards) and the Redocly lint.
