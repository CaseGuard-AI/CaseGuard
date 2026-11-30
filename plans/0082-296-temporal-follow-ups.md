> **Status:** Done · **Issue:** [#296](https://github.com/CaseGuard-AI/CaseGuard/issues/296) · **PR:** [#304](https://github.com/CaseGuard-AI/CaseGuard/pull/304)

# #296: temporal follow-ups from the #284 review

## Context
The #284 review of the temporal wiring (plan 0080) left three gaps. A section that was not in force on the answer's date raised no flag, although PRD §7 step 3 lists `repealed` as a currency flag and §7 makes it blocking. `CitationTemporal.message` is English only, and the contract did not say who it is for. Drafting citations went through the same trust layer as research but never got the temporal block, so a drafted statute citation showed no badge.

## Change
- **`repealed` flag** (`trust/verify.py`). `verify_citation` adds the blocking `repealed` flag when the temporal block's status is `not_in_force`. `decide()` already treats it as blocking, so the citation becomes `needs_review`. `before_coverage` and `not_curated` raise no flag. `superseded_version` stays unused: without a date the current version is quoted. `VERIFIER_VERSION` is now `m2-temporal-1`.
- **Contracts** (`ai.v1.yaml`, generated `api.v1.ts`). The `not_in_force` bullet and the `TrustFlag` description say that `not_in_force` raises `repealed`. `CitationTemporal.message` is documented as an English diagnostic for logs and debugging; clients build display text from `status`, `asOf` and `validTo`, as the web `TemporalBadge` does. It is not localised.
- **Drafting** (`drafting/assist.py`). `draft_section` runs `coverage_for(conn, passages, None)` on the retrieval connection, so each cited statute section is resolved as of today (drafting has no `lawAsOf`, so no text is swapped). The blocks go to `verify_markers`, are stored with the citation and come back on `GET /ai/v1/citations/{id}`. The lookups are added to the trace's `models.temporal`, in the same shape as research.
- **web.** The drafting `CitationRow` shows `TemporalBadge` next to the flag chips.

## Verification
- `services/ai/tests/test_temporal_wiring.py`: the repealed s.4A case on 2019-01-01 now asserts the `repealed` flag and `needs_review`. New no-DB units: `not_in_force` raises `repealed` and blocks a citation whose support passed; `before_coverage`, `not_curated` and `in_force` raise no `repealed`. The fake-act engine is a shared `fake_act_engine()` context manager.
- `services/ai/tests/test_drafting.py`: with the fake act loaded, a drafted citation of s. 3 carries `temporal.status == "in_force"` (curated, not historical), `GET /ai/v1/citations/{id}` returns the same block, and the trace lists the lookup. The `draft` fixture is now a thin wrapper over a `drafter()` context manager.
- `apps/web/test/drafting.test.tsx`: a section citation with a temporal block shows "Version history available".
- ruff check and format, the services/ai pytest, web test/lint/typecheck/build, contracts lint and the apps/api tests pass.
