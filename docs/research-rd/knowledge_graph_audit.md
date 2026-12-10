# CaseGuard AI — Knowledge Graph Code & Corpus Audit

> **Branch:** `feature/rag-issue-retrieval-gate` · **Audit Script:** [graph_audit.py](file:///c:/Users/It%20Zone/Desktop/Github/CaseGuard/services/ai/src/caseguard_ai/eval/graph_audit.py)

---

## 1. Code-Verified Defects Found on `staging` & Remediated in Stage 2b

| # | Defect on `staging` (`936d2d9`) | Source Location | Impact | Remediation Applied on `feature/rag-issue-retrieval-gate` |
|---|---|---|---|---|
| 1 | Missing civil seed acts (`CA`, `SRA`, `LA`, `PTLA`, `FRDLA`) | `graph/citations.py:60-86` | Zero `CITES_SECTION` edges for 3 of 8 seed statutes | Added all 10 codes + aliases to `CODES` in `graph/citations.py` |
| 2 | Section hyphen identity split (`"s.489F PPC"` vs `"s.489-F PPC"`) | `citations.py:113` vs `build.py:379` | Citation and amendment edges landed on disconnected duplicate nodes | Unified via `canonical_section_number()` shared by `citations.py` & `build.py` |
| 3 | Compound section lists dropped (`"ss. 302, 324, 34 PPC"`, `"u/s 489-F/34 PPC"`) | `graph/citations.py:94` | Missed multi-section citations in Pakistani judgments | Added compound list & non-overlapping act-first parser in `graph/citations.py` |
| 4 | `statute` and `court` P0 entities omitted | `graph/build.py` | Only 3 of 5 P0 entity types emitted | Emitted canonical `statute:{ABBR}` and normalized `court:{CODE}` entities in `build.py` |
| 5 | Mutual `CONNECTED_CASE` references could create duplicate reverse edges | `graph/build.py:237-245` | Duplicate undirected links | Canonical unordered pair deduplication in `build.py` + bidirectional query in `traverse.py` |
| 6 | NULL-provenance rows could duplicate in `corpus.graph_edges` | `0002_graph.py:93-99` | Duplicate amendment/NULL-provenance edges | Added partial unique index `graph_edges_null_provenance_key` (migration `0005` + `db/tables.py`) |
| 7 | `FR-RES-3` & `FR-TRUST-7` unintegrated in normal Research Hub answers | `research/answer.py`, `trust/verify.py` | Graph never expanded retrieval; `OVERRULES` checked in Precedents only (`FR-TRUST-10` mismatch) | Built `graph/expand.py` wired into `answer.py` (`PipelineConfig.graph`) + unified `graph_legal_status()` in `trust/verify.py` |
| 8 | `GET /sources/{sourceId}` never returned passage excerpts | `research/store.py`, `api/v1.py` | Citation/graph navigation lacked exact section/chunk excerpts (`FR-RES-7`) | Extended `get_source` & `/ai/v1/sources/{sourceId}` with optional `chunkId`/`sectionId`/`locator` returning real `excerpt` & `exactPassageFound` |

---

## 2. Live Runtime 2 Graph Audit & 50-Edge Manual Audit (`PENDING RUNTIME 2 EXECUTION`)

- Live entity counts by type (`statute`, `section`, `judgment`, `court`, `amendment_act`): `PENDING RUNTIME 2 EXECUTION` (`graph_audit_after.json`).
- Live edge counts by all 9 P0 types, disconnected entities, duplicate edges, missing provenance, verification/method distributions, and depth-1 / depth-2 traversal latency: `PENDING RUNTIME 2 EXECUTION`.
- Stratified 50-edge manual accuracy audit (precision + 95% Wilson CI + annotator count disclosure): `PENDING RUNTIME 2 EXECUTION`.
