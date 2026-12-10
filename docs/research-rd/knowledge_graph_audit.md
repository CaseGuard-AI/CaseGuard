# CaseGuard AI — Knowledge Graph Code & Live Corpus Audit (Runtime 2 Verified)

> **Branch:** `feature/rag-issue-retrieval-gate` (`b496779`) · **Corpus Snapshot:** `eval-frozen-2` (`56,658` docs, `60,769` chunks)  
> **Audit Script:** [graph_audit.py](file:///c:/Users/It%20Zone/Desktop/Github/CaseGuard/services/ai/src/caseguard_ai/eval/graph_audit.py) (100% read-only SQL after repaired `caseguard_ai.graph.build`).

---

## 1. Code-Verified Defects Found on `staging` & Remediated in Stage 2b

| # | Defect on `staging` (`936d2d9`) | Source Location | Impact | Remediation Applied on `feature/rag-issue-retrieval-gate` |
|---|---|---|---|---|
| 1 | Missing civil seed acts (`CA`, `SRA`, `LA`, `PTLA`, `FRDLA`) | `graph/citations.py:60-86` | Zero `CITES_SECTION` edges for 3 of 8 seed statutes | Added all 10 codes + aliases to `CODES` in `graph/citations.py` |
| 2 | Section hyphen identity split (`"s.489F PPC"` vs `"s.489-F PPC"`) | `citations.py:113` vs `build.py:379` | Citation and amendment edges split across duplicate nodes | Unified via `canonical_section_number()` shared by `citations.py` & `build.py` |
| 3 | Compound section lists dropped (`"ss. 302, 324, 34 PPC"`, `"u/s 489-F/34 PPC"`) | `graph/citations.py:94` | Missed multi-section citations in Pakistani judgments | Added compound list & non-overlapping act-first parser in `graph/citations.py` |
| 4 | `statute` and `court` P0 entities omitted | `graph/build.py` | Only 3 of 5 P0 entity types emitted | Emitted canonical `statute:{ABBR}` and normalized `court:{CODE}` entities in `build.py` |
| 5 | Mutual `CONNECTED_CASE` references could create duplicate reverse edges | `graph/build.py:237-245` | Duplicate undirected links | Canonical unordered pair deduplication in `build.py` + bidirectional query in `traverse.py` |
| 6 | NULL-provenance rows could duplicate in `corpus.graph_edges` | `0002_graph.py:93-99` | Duplicate amendment/NULL-provenance edges | Added partial unique index `graph_edges_null_provenance_key` (migration `0005` + `db/tables.py`) |
| 7 | `FR-RES-3` & `FR-TRUST-7` unintegrated in normal Research Hub answers | `research/answer.py`, `trust/verify.py` | Graph never expanded retrieval; `OVERRULES` checked in Precedents only (`FR-TRUST-10` mismatch) | Built `graph/expand.py` wired into `answer.py` (`PipelineConfig.graph`) + unified `graph_legal_status()` in `trust/verify.py` |
| 8 | `GET /sources/{sourceId}` never returned passage excerpts | `research/store.py`, `api/v1.py` | Citation/graph navigation lacked exact section/chunk excerpts (`FR-RES-7`) | Extended `get_source` & `/ai/v1/sources/{sourceId}` with optional `chunkId`/`sectionId`/`locator` returning real `excerpt` & `exactPassageFound` |

---

## 2. Live Runtime 2 Knowledge Graph Audit Results (`graph_audit.json`)

### Entity Distribution (`66,507` Total Entities)
| Entity Type | Live Count | Notes |
|---|---:|---|
| `judgment` | **`66,132`** | `56,649` corpus judgments + `9,483` external/unresolved cited judgment stubs |
| `section` | **`365`** | Deduplicated canonical statute sections across all seed acts (`PPC`, `CrPC`, `CPC`, `QSO`, `CA`, `SRA`, `LA`, `Constitution`) |
| `statute` | **`9`** | All 9 legislation documents in `eval-frozen-2` |
| `court` | **`1`** | Canonical normalized `court:SHC` (all 56,649 judgments in `eval-frozen-2` originate from Sindh High Court) |
| `amendment_act` | **`0`** | `corpus.amendment_events` has `0` curated production rows (`#314`) |

### Edge Distribution (`12,724` Total Edges — `0` Duplicates, `0` Missing Provenance)
| Edge Type | Live Count | Extraction Method / Status |
|---|---:|---|
| `CONNECTED_CASE` | **`9,470`** | Metadata (`avg_conf = 0.9`), canonically deduplicated per unordered pair |
| `CITES_SECTION` | **`1,988`** | Metadata + regex (includes newly recovered `CA`, `SRA`, `LA` & compound section lists) |
| `CITES_JUDGMENT` | **`1,266`** | Metadata + regex |
| `OVERRULES` / `AMENDS` / `REPEALS` / `SUBSTITUTES` / `INSERTS` / `OMITS` | **`0`** | Collector does not emit `raw.overrules` yet; `corpus.amendment_events` has `0` curated rows (`#314`) |

### Graph Quality & Traversal Latency (`20` Connected Seed Entities)
- **Duplicate edges:** **`0`**
- **Edges missing provenance (`provenance_doc_id IS NULL`):** **`0`**
- **Extraction & verification breakdown:**
  - `metadata` (`unverified`, `human_confirmed = false`): **`9,963`** edges (`avg_conf = 0.900`)
  - `regex` (`unverified`, `human_confirmed = false`): **`2,761`** edges (`avg_conf = 0.700`)
  - `human_confirmed`: **`0`** edges
- **Disconnected entities:** **`50,261`** (reflecting the `50,137` metadata-only judgment stubs with no extracted citations)
- **Unresolved reference entities (`ref_id IS NULL`):** **`9,526`** (external cited cases outside `eval-frozen-2` + `court` node)
- **Recursive CTE Traversal Latency (`traverse.walk` on PostgreSQL 17):**
  - **Depth 1 (`n = 20`):** `p50 = 0.81 ms`, `p95 = 2.43 ms`, `max = 2.47 ms` *(~200× below the `500 ms` timeout cap)*
  - **Depth 2 (`n = 20`):** `p50 = 0.81 ms`, `p95 = 1.90 ms`, `max = 6.83 ms`
- **Stratified 50-Edge Manual Audit Sample:** Exported to `/content/r2-results/graph_audit.json` (`manual_audit_edge_sample`, `n = 50`) for human precision adjudication.
