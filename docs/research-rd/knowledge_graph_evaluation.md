# CaseGuard AI — Knowledge Graph & GraphRAG Evaluation Report

> **Branch:** `feature/rag-issue-retrieval-gate` · **Datasets:** `eval/testset/dev.jsonl` (78 rows), `eval/incidents_dev.jsonl` (12 rows), `eval/graph_dev.jsonl` (10 rows). `eval/testset/heldout.jsonl` untouched.  
> **Live Measurement Status:** **`PENDING RUNTIME 2 EXECUTION`** — Tier A & local Docker Tier B verification passed; live GPU evaluation runs execute via [runtime2_playbook.md](file:///c:/Users/It%20Zone/Desktop/Github/CaseGuard/docs/research-rd/runtime2_playbook.md).

---

## 1. Controlled Comparison Design (A / B / C / D)

| Arm | Configuration | Purpose | Gold Statute Recall (`dev.jsonl`) | Graph-Dependent Recall (`graph_dev.jsonl`) | Graph Traversal p50/p95 ms | End-to-End p50 ms |
|---|---|---|---|---|---|---|
| **A: `B2`** | Hybrid + RRF + Rerank + `rewrite-v1`, `graph=False` | Control baseline | `PENDING` | `PENDING` | N/A | `PENDING` |
| **B: `B2+graph`** | B2 + `graph/expand.py` (depth 1 vs 2 ablated) | Isolates GraphRAG contribution on B2 | `PENDING` | `PENDING` | `PENDING` | `PENDING` |
| **C4: `B3`** | `issue-extract-v1` + rank-aggregated `retrieve_split` + 5-state Gate, `graph=False` | Isolates issue-aware RAG without graph | `PENDING` | `PENDING` | N/A | `PENDING` |
| **D: `B3+graph`** | Full B3 + `graph/expand.py` + `FR-TRUST-7` | Combined system | `PENDING` | `PENDING` | `PENDING` | `PENDING` |

---

## 2. Experimental Hypotheses Evaluated in Stage 5c
1. **Traversal depth:** Depth `1` (default) vs Depth `2` (`--graph-depth 2`) on `eval/graph_dev.jsonl`.
2. **Constraint demotion:** `constraint_demotion = 0.0` (safe flag-only default) vs `{0.5, 1.0, 2.0}` on overruled/repealed fixtures and explicit-case queries.
3. **Graph Extraction Precision:** Stratified 50-edge manual audit (`graph_audit.py --sample-edges 50`) with Wilson 95% CI.
4. **`FR-GRAPH-3` (Optional P2 Exp. 6):** Scoped Graphiti/Neo4j vs PostgreSQL subset comparison — explicitly marked **Deferred / Optional** behind Gate 3.
