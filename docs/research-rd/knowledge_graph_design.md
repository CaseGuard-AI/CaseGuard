# CaseGuard AI — Knowledge Graph Semantics, GraphRAG Architecture & FR Traceability

> **Branch:** `feature/rag-issue-retrieval-gate` · **System of Record:** PostgreSQL 17 (`ADR-0003`)

---

## 1. Complete P0 Entity & Edge Taxonomy (Verified in Schema & `graph/build.py`)

### 5 P0 Entity Types
- `statute` (`statute:{ABBR}`, `ref_table='documents'`, `ref_id=document_uuid`)
- `section` (`s.{CANON_NUM} {ABBR}` / `Art.{CANON_NUM} Constitution`, unified hyphen normalization `489-F -> 489F`)
- `judgment` (`doc:{document_uuid}` or unresolved `cite:{NORM_CITE}`)
- `court` (`court:{CODE}`, alias-deduplicated e.g. `SHC`, `SC`, `LHC`, `IHC`, `PHC`, `BHC`, `FSC`)
- `amendment_act` (`doc:{document_uuid}` or `act:{slug}`)

### 9 P0 Edge Types, Directionality & Legal-Status Policy
| Edge Type | Direction (`src` → `dst`) | Legal Meaning | Blocking / Demotion Policy |
|---|---|---|---|
| `CITES_SECTION` | `judgment` → `section` | Judgment cites statutory section | Non-blocking (expansion only) |
| `CITES_JUDGMENT` | `citing_judgment` → `cited_judgment` | Judgment cites judgment | Non-blocking (expansion only) |
| `CONNECTED_CASE` | Canonical undirected (deduplicated per unordered pair; queried bidirectionally) | Procedural linkage (`raw.connected_cases`) | Non-blocking (expansion only) |
| `AMENDS` | `amendment_act` → `section` | Modifies section text from `valid_from` | **NEVER auto-blocks/demotes** (`amended_since` only when `valid_from > law_as_of`) |
| `SUBSTITUTES` | `amendment_act` → `section` | Replaces section version from `valid_from` | **NEVER auto-blocks/demotes** |
| `INSERTS` | `amendment_act` → `section` | Inserts new section from `valid_from` | **NEVER auto-blocks/demotes** |
| `OMITS` | `amendment_act` → `section` | Omits/deletes section from `valid_from` | Blocking `repealed` **ONLY** if verified/confirmed & `valid_from <= law_as_of` |
| `REPEALS` | `amendment_act` → `section` | Repeals section from `valid_from` | Blocking `repealed` **ONLY** if verified/confirmed & `valid_from <= law_as_of` |
| `OVERRULES` | `overruling_judgment` → `overruled_judgment` | Explicit overruling (**metadata 1.0 or human-confirmed ONLY — never LLM inference**) | Blocking `overruled` **ONLY** if verified/confirmed/metadata-1.0 & `valid_from <= law_as_of` |

---

## 2. GraphRAG Execution & Legal-Status Gating (`graph/expand.py`)
- **FR-CASE-6 Isolation:** Only public `corpus.*` seeds (top 10) enter `expand_and_constrain`; private `ai.case_chunks` are stripped prior to SQL traversal.
- **Bounded Traversal:** Depth `1` default (depth `2` supported for ablation), `max_statute=6`, `max_judgment=6`, `statement_timeout=500ms` with graceful empty fallback.
- **Verification & Conflict Gating:** `unverified`/`needs_review` edges never emit blocking flags or demotions; contradicting verified repeal + post-repeal amendment raises non-overridable blocking `conflict` flag (`FR-TRUST-7`, `FR-TRUST-9`); `constraint_demotion=0.0` (flag-only) is safe default.

---

## 3. Current Status vs. Planned Acceptance Criteria (5-State Taxonomy)

| FR ID | PRD Pri | Current Status on `feature/rag-issue-retrieval-gate` | Evidence / Remaining Gate |
|---|---|---|---|
| **FR-GRAPH-1** | P0 | `Implemented — Not Live-Verified` (Tier A+B local tests passing) | Needs Runtime 2 `graph_audit.py` + 50-edge manual audit |
| **FR-GRAPH-2** | P0 | `Implemented — Not Live-Verified` (machinery) / `Not Measurable With Current Data` (0 curated prod rows `#314`) | Live seed histories remain human-blocked (`#314`) |
| **FR-RES-3** | P0 | `Implemented — Not Live-Verified` (Tier B DB diff test passing) | Needs Runtime 2 GraphRAG A/B/C/D measured eval |
| **FR-PREC-2** | P0 | `Implemented & Verified` (Tier A+B DB tests passing) | Verified all 5 entities, 9 edges, canonical `CONNECTED_CASE`, `OVERRULES` rule |
| **FR-PREC-3** | P0 | `Implemented & Verified` (Research API `graphProvenance` via trust store) | P1 UI badges gated behind Gate 2 |
| **FR-TRUST-7** | P0 | `Implemented & Verified` (Tier A+B `OVERRULES`/`REPEALS`/`conflict`/`law_as_of` tests passing) | Unified across Research & Precedents (`FR-TRUST-10`) |
| **FR-RES-7** | P0 | `Implemented & Verified` (Tier B exact excerpt & `exactPassageFound` tests passing) | Extended `GET /ai/v1/sources/{sourceId}` |
| **FR-CASE-6** | P0 | `Implemented & Verified` (SQL scope + public-only graph seeds) | Verified via DB isolation test |
| **FR-PREC-1 / FR-PREC-4 / FR-I18N-1..2 (new UI)** | P1 | `Planned` (Gate 2 — P1 Frontend, pending approval after P0) | Interactive SVG graph canvas + details drawer + exact passage navigation |
| **FR-GRAPH-3** | P1 | `Deferred` (Gate 3 — Optional P2 Exp. 6) | Scoped Graphiti/Neo4j vs PostgreSQL subset comparison |
| **FR-TEMP-7** | P2 | `Deferred` | Explicitly tracked as incomplete |
