# CaseGuard AI — P0 Implementation & Evaluation Plan (Archival Reference)

> **Branch:** `feature/rag-issue-retrieval-gate` · **Base Commit:** `staging` @ `936d2d9bf4d090baf64be9ab7c1b4c550ff81e84` · **Remote Backup:** `origin/backup/pre-rag-improvements-2026-12-10`  
> **Repo Plan File:** [0093-rag-issue-retrieval-gate.md](file:///c:/Users/It%20Zone/Desktop/Github/CaseGuard/plans/0093-rag-issue-retrieval-gate.md)

## Implemented P0 Components (Stages 0–4)

1. **Stage 0 (Complete):** Verified `staging` @ `936d2d9bf4d090baf64be9ab7c1b4c550ff81e84`, created & remotely verified `backup/pre-rag-improvements-2026-12-10`, created `feature/rag-issue-retrieval-gate`.
2. **Stage 1 (Complete):** Versioned prompts (`issue_extract_v1.py`, `evidence_gate_v1.py`, `answer_v3.py`), safe issue extraction (`research/issue_extract.py`) with stable IDs & zero silent truncation, and 5-state fail-closed Evidence Quality Gate (`research/evidence_gate.py`).
3. **Stage 2a (Complete):** Multi-query per-query cross-encoder reranking with weighted RRF rank aggregation and adaptive statute/judgment merge (`retrieval/multi_query.py`, `retrieval/hybrid.py`).
4. **Stage 2b (Complete):** Knowledge Graph citation/identity fixes (`CA`/`SRA`/`LA`/`PTLA`/`FRDLA`, compound lists, unified hyphen normalization, all 5 P0 entity types, canonical undirected `CONNECTED_CASE`, NULL-provenance migration `0005` + `db/tables.py`), `graph/expand.py` GraphRAG + legal-status safety (`FR-RES-3`, `FR-TRUST-7`), unified `trust/verify.py`, and exact passage excerpts on `GET /ai/v1/sources/{sourceId}` (`FR-RES-7`).
5. **Stage 3 (Complete):** Opt-in `PipelineConfig` wiring in `research/answer.py` (`DEFAULT_PIPELINE == B2` unchanged), `ask_cli.py` (`--enhanced`, `--graph`), `eval/run.py` ablation arms, runtime-derived zero-secret manifest v2 with full-payload secret scanner (`eval/manifest.py`), read-only Runtime 2 audit scripts (`corpus_audit.py`, `graph_audit.py`), and strictly disjoint benchmarks (`eval/incidents_dev.jsonl`, `eval/graph_dev.jsonl`, `eval/judgment_calib.jsonl`).
6. **Stage 4 (Verified Locally):** Tier A offline (`ruff`, `pytest`, `pnpm lint/typecheck/test`, `FROZEN.sha256`) and Tier B local Docker PostgreSQL 17 + pgvector integration suite.

## Next Gate: Stage 0.5 & Stage 5a–5c (Isolated Colab Runtime 2)
Follow [runtime2_playbook.md](file:///c:/Users/It%20Zone/Desktop/Github/CaseGuard/docs/research-rd/runtime2_playbook.md) strictly on a fresh isolated Runtime 2 (keeping Runtime 1 100% untouched) to collect live corpus & KG audits, NLI threshold eval, mandatory `staging`-vs-`feature` B2 parity, and controlled Exp. 1 + GraphRAG A/B/C/D results.
