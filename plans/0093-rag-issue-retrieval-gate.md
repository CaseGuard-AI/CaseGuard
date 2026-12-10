# 0093: Issue-Aware Multi-Query Retrieval, 5-State Evidence Gate & GraphRAG

> **Status:** In progress · **Issue:** – · **PR:** –

## Goal

Improve natural-language legal incident research and Knowledge Graph integration on `feature/rag-issue-retrieval-gate` while preserving 100% deterministic `B2` parity (`DEFAULT_PIPELINE` stays `B2` until evaluated):

1. **Safe Legal Issue Extraction (`issue-extract-v1`):** Stable issue IDs (`issue_1..issue_4`), explicit truncation/omission signaling (`total_issues_detected`, `issues_truncated`, `omitted_issue_summaries`, `needs_scope_clarification`), separate validation of statutes/sections/jurisdictions/concepts, and focused statute/judgment retrieval queries.
2. **Per-Query Retrieval & Rank-Based Reranking Aggregation (`retrieve_split`):** Statute/rule track (`STATUTE_KINDS = ("statute", "rule")`) separated from judgment track (`JUDGMENT_KINDS = ("judgment",)`), per-query cross-encoder reranking aggregated via weighted RRF over per-query ranks (no cross-query `max()` logit mixing), adaptive merge with zero forced quotas, and `FR-CASE-6` scope isolation.
3. **5-State Issue-Level Evidence Quality Gate (`evidence-gate-v1`):** Strict bijective issue-partition validation (`supported` / `partial` / `unsupported`), explicit partial-only handling, clarification/truncation propagation, and fail-closed default (`abstain_gate_failed`) on gate failure until deterministic fallback is independently calibrated.
4. **Knowledge Graph Defect Repair & GraphRAG (`FR-GRAPH-1`, `FR-RES-3`, `FR-PREC-2`, `FR-PREC-3`, `FR-TRUST-7`, `FR-RES-7`):** Add `CA`/`SRA`/`LA` + compound section lists, fix `489-F` vs `489F` hyphen identity split, emit all 5 P0 entity types, canonical undirected `CONNECTED_CASE`, NULL-safe edge uniqueness, metadata/human-only `OVERRULES`, verification-status & `law_as_of` gating, `graph/expand.py` wired into `research/answer.py`, unified `trust/verify.py` legal-status checks, and `GET /sources/{sourceId}` exact passage excerpts.
5. **Runtime-Derived Zero-Secret Evaluation Manifest v2 & Controlled Ablations:** Full-payload secret scanner, mandatory `staging`-vs-`feature` B2 parity, incremental B2/B3/GraphRAG ablations, separated statute/judgment calibration, and `docs/research-rd/` reports including `make_presentation.md`.

## Safety Constraints

- `staging` preserved (`936d2d9bf4d090baf64be9ab7c1b4c550ff81e84`); remote backup `backup/pre-rag-improvements-2026-12-10` verified on `origin`.
- `eval/testset/heldout.jsonl` untouched (`FROZEN.sha256` verified).
- Colab Runtime 1 untouched; all live audits & experiments run strictly in isolated Runtime 2.
- Prompts are strictly versioned (`issue_extract_v1.py`, `evidence_gate_v1.py`, `answer_v3.py`).

## Verification & Evidence

- [x] Stage 1–3 offline unit tests (`ruff check`, `ruff format --check`, offline `pytest -q`, `pnpm lint && pnpm typecheck && pnpm test`, `eval.testset check` / `FROZEN.sha256`)
- [x] Stage 4 local Docker scratch-DB integration tests (`AI_TEST_DATABASE_URL` + `APP_TEST_DATABASE_URL` on `127.0.0.1:5439`, full `services/ai` suite: 0 failures, 2 skipped)
- [ ] Stage 5a Runtime 2 read-only corpus & KG audits + NLI `support_eval`
- [ ] Stage 5b Mandatory `staging` vs `feature` B2 parity run
- [ ] Stage 5c Controlled Exp. 1 + incremental B3 & GraphRAG A/B/C/D ablations (numbers recorded here after runs)
