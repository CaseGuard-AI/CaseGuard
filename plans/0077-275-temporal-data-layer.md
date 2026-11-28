> **Status:** Done · **Issue:** [#275](https://github.com/CaseGuard-AI/CaseGuard/issues/275) · **PR:** [#277](https://github.com/CaseGuard-AI/CaseGuard/pull/277)

# #275: the temporal (b) data layer

## Context
PRD §10 option (b) and FR-TEMP-1..6 / FR-GRAPH-2 need amendment events, curated section versions and an as-of-date query. No real history is recorded yet. This issue builds only the machinery and tests it against an invented act. Wiring it into answers, contracts and the UI is a later issue.

## Change
- **Migration `0004_temporal`** and the mirror in `db/tables.py`:
  - `corpus.amendment_events` has the act code, `event_key` (unique per act), `section_id`, `change_type` (amend/substitute/insert/omit/repeal), the amending act's title, `amending_document_id`, `commencement_date` (nullable), `source_url`, `extraction_method`, `needs_confirmation`, `human_confirmed`, `verification_status`, `last_verified_on`, `provenance` and timestamps.
  - `corpus.section_versions` has the act code, `section_id`, heading, full text, `[valid_from, valid_to)`, `recorded_at`, `is_current`, `introduced_by`, `verification_status`, `last_verified_on`, `source_url`, `source_document_id`, `provenance` and timestamps.
  - Constraints: `is_current = (valid_to IS NULL)`, `valid_to > valid_from`, one row per (act, section, valid_from), and a partial unique index allowing one current version per section. A `BEFORE DELETE` trigger refuses deletes (FR-TEMP-1).
  - There are no foreign keys into `corpus.documents`, the same choice as `graph_entities.ref_id`, because a dump restore truncates the documents.
- **`caseguard_ai.temporal`**:
  - `curation.py` is a strict YAML format with all problems reported at once. It checks that versions are ordered and don't overlap, derives `valid_to`, and allows a gap or a closed last version only with a repeal or omit event on that day. Every `introduced_by` must name an event for the same section with the same date. An event needs a declared section and a source URL, and a missing commencement requires `needs_confirmation`.
  - `store.py:load` is an idempotent upsert in one transaction. It refuses a file that drops a recorded version. Events that left the file are removed.
  - `store.py:as_of` returns `in_force` (the version, its period and the amendments since), or `before_coverage`, `not_in_force` or `not_curated`. In those three cases no text is returned.
  - `cli.py` provides `pnpm temporal:load` and `pnpm temporal:as-of`.
- **`graph/build.py`**: `sync_amendment_edges` mirrors `amendment_events` as AMENDS/SUBSTITUTES/INSERTS/OMITS/REPEALS edges. Each edge runs from an `amendment_act` entity to the same section entity CITES_SECTION uses. A NULL provenance is matched with `IS NOT DISTINCT FROM`. The citation pass's stale-edge delete now skips amendment types.
- **Not dumped:** the curation YAML in git is the source. Reload after a restore.
- Docs: `docs/engineering/temporal-curation.md` and a section in the services/ai README.

## Tests
- `tests/test_temporal.py` covers parsing and every validation rule, load idempotence (`recorded_at` doesn't move), a new amendment closing the current version, the refusal to drop versions, the delete trigger, and `as_of` on both sides of each amendment. It also covers before coverage, after repeal, not curated, the amendment edges and their idempotence, and edge provenance once the amending act is in the corpus.
- `tests/test_migrations.py` adds the new tables to the round trip, plus constraint checks and app read access.

## Out of scope
- Any real statute history.
- Collector record-time snapshots (§10.3).
- answer.py/retrieval wiring, contracts and the UI badge.

## Verification
`uv run pytest`, `ruff check`, `ruff format --check` and mypy in services/ai.
