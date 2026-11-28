> **Status:** Done · **Issue:** [#274](https://github.com/CaseGuard-AI/CaseGuard/issues/274) · **PR:** [#278](https://github.com/CaseGuard-AI/CaseGuard/pull/278)

# #274: SEC-8 marker leakage tests

## Context
SEC-8 (PRD §9) blocks release. `services/ai/tests/test_retrieval.py` already has the FR-CASE-6 marker-document test for retrieval. Nothing yet tested that a user's private case content stays out of the knowledge graph, precedent search, ask, drafting, ingestion scope and the apps/api responses. Tests only. If a test finds a leak, the fix goes in a separate PR.

## Change
- `services/ai/tests/test_leakage.py`. User A's case chunk holds `MARKER` ("zebraquokka"), a marker law-report citation (`2099 SCMR 4242`) and a marker section (`section 4099 Cr.P.C.`). The markers can't occur inside a UUID, so a match is never chance. Every scope test has a positive control: A, inside her own case, does see the marker.
  - **Graph:** a control shows the marker text would make graph facts if it were a judgment. After `build()`, no `corpus.graph_entities` / `corpus.graph_edges` row (as `row_to_json`) contains a marker or a case chunk or document id, and a rebuild adds nothing.
  - **Precedents:** `/precedents/search` (marker word, citation and section queries) and `/{sourceId}/relationships` for every hit never return marker content. The marker section filter finds nothing, and a case document id has no relationships (404). A spy on `retrieve()` checks that precedent search always passes a scope with no cases and gets back corpus candidates only, so it fails if search ever widens the scope.
  - **Ask and drafting:** a fake gateway acts as an exfiltrating model: it cites every passage and quotes the marker wherever it sees it. With B's scope (no case, his own case, A's case id, both), the marker never reaches the model's messages, the response, the stored citations or the stored answer trace. A case document is never served by `/sources/{id}` (404).
  - **Ingestion:** `ai.case_chunks` rows carry only the submitter's `(user_id, case_id)`. B submitting under A's case id writes B's user id, which A's scope never retrieves. A storage key of another user is a 400 and writes no ingestion row. End to end, B never retrieves A's uploaded marker.
- `apps/api/test/leakage.test.ts`. The fake AI behaves like services/ai: a case's private passage comes back only when the scope names that case and its owner, and citations are served by id alone. Alice's conversation is titled with the marker, and her draft is saved with the marker in its title and with an assisted section that carries a marker citation. Controls show that Alice gets the marker from every route Bob is checked on. Through ask, drafts (assist, list, read, export), citations and sources, Bob never receives it. Every scope sent for Bob is his own user id and only his own cases. Alice's citation ids are refused before services/ai is asked, including by the export of her draft. Every response status is asserted before the body is read.
  - **Sources (a contract assumption):** apps/api `GET /sources/:id` has no case check and passes every id through. The test records that pass-through and the 404 that services/ai returns. The scoped check for private case documents (#101) should replace this with "404 before services/ai is asked".

## Mutation check (not committed)
Removing the three `cc.user_id = CAST(:user_id AS uuid)` predicates in `retrieval/hybrid.py` fails 10 tests in `test_leakage.py` (ask/draft × B's scopes, the stored traces, both ingestion→retrieval tests) plus the 2 existing `test_retrieval.py` scope tests. The graph and precedent tests don't depend on that filter and stay green.

## Out of scope
- Any fix. No leak was found.
- A case check in apps/api `/sources/{id}` (#101). It passes ids through to services/ai today. That is safe only because services/ai serves corpus documents alone, which `test_a_case_document_is_never_served_as_a_source` pins.

## Verification
`uv run pytest`, `ruff check`, `ruff format --check` in services/ai. `pnpm test`, lint and typecheck in apps/api.
