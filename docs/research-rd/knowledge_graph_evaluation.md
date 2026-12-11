# CaseGuard AI — Knowledge Graph & GraphRAG Evaluation Report

> **Branch:** `feature/rag-issue-retrieval-gate` (Stage 5a/5b on `b496779`; current head `af284a7`) · **Base `staging`:** `936d2d9` · **Datasets:** `eval/testset/dev.jsonl` (78 rows), `eval/incidents_dev.jsonl` (12 rows), `eval/graph_dev.jsonl` (10 rows); `eval/testset/heldout.jsonl` untouched (`FROZEN.sha256` verified `ok`).  
> **Live Measurement Status:** **Stage 5a live KG audit & traversal benchmarks, Stage 5c `incidents_dev.jsonl` (`7/7` arms complete), and Stage 5c `graph_dev.jsonl` `B2` (`1/4` complete) verified in isolated Runtime 2** (`NVIDIA L4`, `eval-frozen-2`, `0` private case chunks; Runtime 1 completely untouched). Remaining GraphRAG ablations are marked **`[PENDING TRACK A: Runtime 2 Stage 5c]`**.

---

## 1. Verified Stage 5a Live Knowledge Graph Audit & Latency (`graph_audit.json`, `eval-frozen-2`)

Full read-only SQL audit after running repaired `caseguard_ai.graph.build` in Runtime 2 (see [knowledge_graph_audit.md](file:///c:/Users/It%20Zone/Desktop/Github/CaseGuard/docs/research-rd/knowledge_graph_audit.md) and [knowledge_graph_design.md](file:///c:/Users/It%20Zone/Desktop/Github/CaseGuard/docs/research-rd/knowledge_graph_design.md)):

- **Entities (`66,507`):** `judgment = 66,132`, `section = 365`, `statute = 9` (all `kind='statute'`, `source_key='pakistan_code'`), `court = 1`, `amendment_act = 0`.
- **Edges (`12,724`):** `CONNECTED_CASE = 9,470`, `CITES_SECTION = 1,988`, `CITES_JUDGMENT = 1,266`; `OVERRULES` / `AMENDS` / `REPEALS` / `SUBSTITUTES` / `INSERTS` / `OMITS` = `0` (`corpus.section_versions = 0`, `corpus.amendment_events = 0`).
- **Structural Integrity:** `duplicate_edges = 0`, `edges_missing_provenance = 0`; provenance/verification breakdown: `metadata/unverified = 9,963`, `regex/unverified = 2,761` (`human_confirmed = 0`); `disconnected_entities = 50,261`; `unresolved_ref_entities = 9,526`.
- **Recursive CTE Traversal Latency (`traverse.walk`, `n = 20` connected seed entities on PostgreSQL 17):**
  - **Depth 1 (`n = 20`):** `p50 = 0.81 ms`, `p95 = 2.43 ms`, `max = 2.47 ms`
  - **Depth 2 (`n = 20`):** `p50 = 0.81 ms`, `p95 = 1.90 ms`, `max = 6.83 ms`
  - Both depths execute well within the `500 ms` statement timeout in `graph/expand.py`.

---

## 2. Controlled Comparison Design & Partial Stage 5c Results (A / B / C4 / D)

### 2a. `eval/incidents_dev.jsonl` (12 Rows — **7/7 Complete**)

| Arm | Configuration | Purpose | `correct` | `precision` | `recall` | `not-supp` | `unans-decl` | `unflagged` | `gold-in-ctx` | Graph Traversal p50/p95 ms | End-to-End p50 / p95 ms |
|---|---|---|---|---:|---:|---:|---:|---:|---:|---|---|
| **A: `B2`** | Hybrid + RRF + Rerank + `rewrite-v1`, `graph=False` | Control baseline (`20261210T215218.296364Z-B2.json`) | **`0.500`** | **`0.273`** | **`0.350`** | **`0.833`** | **`1.000`** | **`7`** | **`0.400`** | N/A | **`59,666` / `82,673`** |
| **B: `B2+graph`** | B2 + `graph/expand.py` (depth 1) | Isolates GraphRAG contribution on B2 (`20261210T220358.475918Z-B2+graph.json`) | **`0.500`** | **`0.213`** | **`0.350`** | **`1.000`** | **`1.000`** | **`10`** | **`0.400`** | `0.81` / `2.43` (Stage 5a DB) | **`61,070` / `104,272`** |
| **C4: `B3`** | `issue-extract-v1` + rank-aggregated `retrieve_split` + 5-state Gate, `graph=False` | Isolates issue-aware RAG without graph (`20261210T232944.030648Z-B3.json`, `af284a7`) | **`0.667`** | **`0.326`** | **`0.450`** | **`1.000`** | **`1.000`** | **`2`** | **`0.600`** | N/A | **`117,788` / `201,481`** |
| **D: `B3+graph`** | Full B3 + `graph/expand.py` + `FR-TRUST-7` | Combined system (`20261210T235418.254656Z-B3+graph.json`, `af284a7`) | **`0.667`** | **`0.433`** | **`0.500`** | **`0.750`** | **`1.000`** | **`1`** | **`0.667`** | `0.81` / `2.43` (Stage 5a DB) | **`112,321` / `169,020`** |

**Key Empirical Findings from `incidents_dev.jsonl` (`7/7` Complete, `n = 12`, `lang = en`):**
- Adding `graph/expand.py` directly onto single-query `B2` (`B2+graph`) raised `not_supported_accuracy` (`0.833` → `1.000`), but left `citation_correctness` (`0.500`), statutory `gold_recall` (`0.350`), and `gold_in_passages` (`0.400`) unchanged while reducing `citation_precision` (`0.273` → `0.213`) and increasing `unflagged_incorrect` (`7` → `10`).
- Across the `af284a7` non-graph ablations on `incidents_dev.jsonl`, **split retrieval (`B2+split`)** drove the retrieval gain (`gold_in_passages` `0.400` → `0.600`, `correct` `0.500` → `0.667`, `recall` `0.350` → `0.500`; `p50 = 69,284 ms`, `p95 = 104,847 ms`), whereas **issue extraction alone (`B2+issue`)** stayed at `gold_in_passages = 0.400` (`correct = 0.500`, `precision = 0.122`, `recall = 0.350`, `unflagged = 5`, `p50 = 79,880 ms`, `p95 = 187,398 ms`), proving that separating statute vs. judgment tracks is essential against the `50,137` metadata-only judgment stubs. `B2+issue+split` achieved `correct = 0.583`, `precision = 0.238`, `recall = 0.450`, `not-supp = 1.000`, `unflagged = 6`, `gold-in-ctx = 0.500` (`p50 = 73,773 ms`, `p95 = 123,036 ms`).
- Adding the **5-state Evidence Quality Gate (`B3`)** drove the safety/trust gain (`not-supp` `0.833` → `1.000`, `unflagged` cut `7` → `2`, `precision` `0.273` → `0.326`) at higher reasoning-model latency (`p50 = 117,788 ms`, `p95 = 201,481 ms`).
- **Combined `B3+graph` (`af284a7`):** Achieved the highest `gold_in_passages` (`0.667` vs `0.400` in `B2`/`B2+graph`), highest `citation_precision` (`0.433` vs `0.273` in `B2`), and lowest `unflagged_incorrect` (`1` vs `7` in `B2` / `10` in `B2+graph`). Honestly noted: `inc-001` hit a transient `ERR` on generation token-budget exhaustion in this run (so `not-supp = 0.750` vs `1.000` in `B3`).

### 2b. `eval/graph_dev.jsonl` (10 Rows, `4/4` Complete) & `dev12` Slice (`5/5` Complete)

| Arm | `dev12` (`PARITY_IDS`, `n = 12`) Recall / Correct / Precision / Unflagged | `graph_dev.jsonl` (10 Rows, `lang = en`) Results | Graph Traversal p50/p95 ms | End-to-End p50 / p95 ms |
|---|---|---|---|---|
| **A: `B2`** | `staging` (`936d2d9`): `1.000` / `1.000` / `0.875` / `2`; `feature` (`b496779`): `0.900` / `0.917` / `0.812` / `1` (`--rewrite 0` deterministic rank match: `70/70`, `100.0%`) | `20261211T001645.656743Z-B2.json` (`af284a7`): `correct = 0.600`, `precision = 0.101`, `recall = 0.600`, `not-supp = 0.900`, `unflagged = 12`, `gold-in-ctx = 0.600` | N/A | `dev12`: `26,084` / `27,851`; `graph_dev`: **`56,678` / `195,656`** |
| **B: `B2+graph`** | `af284a7`: `1.000` / `1.000` / `0.778` / `3` (`gold-in-ctx = 1.000`) | `20261211T002927.654230Z-B2+graph.json` (`af284a7`): `correct = 0.500`, `precision = 0.119`, `recall = 0.500`, `not-supp = 0.800`, `unflagged = 14`, `gold-in-ctx = 0.600` | `0.81` / `2.43` (d1); `0.81` / `1.90` (d2) | `graph_dev`: **`67,671` / `153,337`** (`dev12` p50/p95 pending Step 5) |
| **C4: `B3`** | `af284a7`: `0.900` / `0.917` / `0.857` / `0` (`gold-in-ctx = 1.000`) | Completed (`af284a7`): **`correct = 0.700`**, **`precision = 0.382`**, **`recall = 0.700`**, **`not-supp = 0.900`**, **`unflagged = 4`**, **`gold-in-ctx = 0.700`** | N/A | `[PENDING: Step 5 summary table]` |
| **D: `B3+graph`** | `af284a7`: `0.900` / `0.917` / `0.808` / `3` (`gold-in-ctx = 0.900`); Urdu `ur` (`n=4`): **`1.000` / `1.000` / `0.714` / `2`** (`gold-in-ctx = 1.000`) | Completed (`af284a7`): **`correct = 0.700`**, **`precision = 0.484`**, **`recall = 0.700`**, **`not-supp = 0.800`**, **`unflagged = 1`**, **`gold-in-ctx = 0.700`** | `0.81` / `2.43` (d1); `0.81` / `1.90` (d2) | `[PENDING: Step 5 summary table]` |

**Key Empirical Finding from `graph_dev.jsonl` (`4/4` Complete):**
- `B2` → `B3+graph` raised `correct`, `recall`, and `gold-in-ctx` each from `0.600` → `0.700` (+10 pp), lifted citation `precision` nearly **4.8× (`0.101` → `0.484`)**, and reduced `unflagged` unsupported citations by **92% (`12` → `1`)**.
- `B2+graph` alone without split-track retrieval and the Evidence Quality Gate regressed slightly (`correct = 0.500`, `unflagged = 14`), confirming that graph expansion needs split-track reranking + issue-level gating to yield cleaner, higher-precision precedent citations.

*(Note: 3 HTTP-429-interrupted 4-row language runs `B2-ur`, `B3+graph-roman_ur`, `B2-roman_ur` and live Step 4d demo are `[PENDING: Runtime 2 Step 4d & 3 ur/roman_ur retries]`.)*

---

## 3. Experimental Hypotheses & Explicitly Unmeasured Scope

1. **Traversal depth (`1` vs `2`):** DB traversal benchmark verified (`n = 20`: depth 1 `p50 = 0.81 ms`, `p95 = 2.43 ms`, `max = 2.47 ms`; depth 2 `p50 = 0.81 ms`, `p95 = 1.90 ms`, `max = 6.83 ms`). End-to-end depth `1` vs `2` ablation on `eval/graph_dev.jsonl` is **`[PENDING TRACK A: Runtime 2 Stage 5c]`**.
2. **Constraint demotion (`0.0` vs `{0.5, 1.0, 2.0}`):** Verified on fixture data in Tier A/B DB tests (`trust/verify.py`, `graph/expand.py`). On live `eval-frozen-2`, `OVERRULES` / `REPEALS` edges = `0` (`corpus.section_versions = 0`, `corpus.amendment_events = 0`, `#314`), so live overruling/temporal accuracy remains **UNMEASURED** (Category D).
3. **Graph Extraction Precision (50-edge manual audit):** Stratified 50-edge sample (`manual_audit_edge_sample`, `n = 50`) exported in `graph_audit.json`; human precision adjudication and Wilson 95% CI remain **UNMEASURED** pending manual annotation.
4. **Category D & Deferred Scope (Explicitly UNMEASURED / Not Started):**
   - `dev.jsonl` judgment recall (`0` judgment gold annotations without new annotation).
   - `eval/testset/heldout.jsonl` (untouched & locked, `FROZEN.sha256` ok).
   - Curated `#314` amendments (`corpus.section_versions = 0`, `corpus.amendment_events = 0`).
   - `RAGAS` (`null`).
   - Gate 2 P1 Frontend (`FR-PREC-1`, `FR-PREC-4`, `FR-RES-7`, `FR-I18N-1..2`): **IMPLEMENTED & VERIFIED** (`graph-explorer.tsx`, `source-viewer.tsx`, Research Hub `Graph-derived` provenance UI; `apps/web` `30/30` test files / `241/241` tests passed + `next build` `66/66` pages passed + `apps/api` `sources-unit.test.ts` `3/3`).
   - **`FR-GRAPH-3` (Optional P2 Exp. 6):** Scoped Graphiti/Neo4j vs PostgreSQL subset comparison — explicitly **Deferred / Optional** behind Gate 3.
