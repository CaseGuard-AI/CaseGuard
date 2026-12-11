# 0093: Issue-Aware Multi-Query Retrieval, 5-State Evidence Gate & GraphRAG

> **Status:** In progress (Gate 1 implementation, Tier A/B DB tests, Stage 5a/5b, and Stage 5c `incidents_dev` 7/7 + `graph_dev` 4/4 + `dev12` 5/5 + Urdu `B3+graph-ur` DONE; Gate 2 P1 Frontend implemented & verified; Step 4d demo & 3 HTTP-429-interrupted `ur`/`roman_ur` retries resuming on Runtime 2) · **Issue:** – · **PR:** –

## Goal

Improve natural-language legal incident research and Knowledge Graph integration on `feature/rag-issue-retrieval-gate` while preserving 100% deterministic `B2` parity (`DEFAULT_PIPELINE` stays `B2` until evaluated):

1. **Safe Legal Issue Extraction (`issue-extract-v1`):** Stable issue IDs (`issue_1..issue_4`), explicit truncation/omission signaling (`total_issues_detected`, `issues_truncated`, `omitted_issue_summaries`, `needs_scope_clarification`), separate validation of statutes/sections/jurisdictions/concepts, and focused statute/judgment retrieval queries.
2. **Per-Query Retrieval & Rank-Based Reranking Aggregation (`retrieve_split`):** Statute/rule track (`STATUTE_KINDS = ("statute", "rule")`) separated from judgment track (`JUDGMENT_KINDS = ("judgment",)`), per-query cross-encoder reranking aggregated via weighted RRF over per-query ranks (no cross-query `max()` logit mixing), adaptive merge with zero forced quotas, and `FR-CASE-6` scope isolation.
3. **5-State Issue-Level Evidence Quality Gate (`evidence-gate-v1`):** Strict bijective issue-partition validation (`supported` / `partial` / `unsupported`), explicit partial-only handling, clarification/truncation propagation, and fail-closed default (`abstain_gate_failed`) on gate failure until deterministic fallback is independently calibrated.
4. **Knowledge Graph Defect Repair & GraphRAG (`FR-GRAPH-1`, `FR-RES-3`, `FR-PREC-2`, `FR-PREC-3`, `FR-TRUST-7`, `FR-RES-7`):** Add `CA`/`SRA`/`LA` + compound section lists, fix `489-F` vs `489F` hyphen identity split, emit all 5 P0 entity types, canonical undirected `CONNECTED_CASE`, NULL-safe edge uniqueness, metadata/human-only `OVERRULES`, verification-status & `law_as_of` gating, `graph/expand.py` wired into `research/answer.py`, unified `trust/verify.py` legal-status checks, and `GET /sources/{sourceId}` exact passage excerpts.
5. **Runtime-Derived Zero-Secret Evaluation Manifest v2 & Controlled Ablations:** Full-payload secret scanner, mandatory `staging`-vs-`feature` B2 parity, incremental B2/B3/GraphRAG ablations, separated statute/judgment calibration, and `docs/research-rd/` reports including [make_presentation.md](file:///c:/Users/It%20Zone/Desktop/Github/CaseGuard/docs/research-rd/make_presentation.md).

## Safety Constraints & Commits

- Original `staging` preserved (`936d2d9bf4d090baf64be9ab7c1b4c550ff81e84`); remote backup `backup/pre-rag-improvements-2026-12-10` (`936d2d9`) verified on `origin`.
- `feature/rag-issue-retrieval-gate`: Runtime 2 Stage 5a/5b executed on `b496779`; current head `af284a7` applies the reasoning-budget fix in [issue_extract.py](file:///c:/Users/It%20Zone/Desktop/Github/CaseGuard/services/ai/src/caseguard_ai/research/issue_extract.py#L451-L463) and [evidence_gate.py](file:///c:/Users/It%20Zone/Desktop/Github/CaseGuard/services/ai/src/caseguard_ai/research/evidence_gate.py#L580-L620) (`max_tokens=None` + `generation` role routing when `llm_judge_max_tokens < 4096`) after diagnosing why pre-fix `B2+issue` dropped `inc-001` under Nemotron-3.5 reasoning starvation.
- `eval/testset/heldout.jsonl` untouched (`eval.testset check`: `heldout.jsonl matches FROZEN.sha256` -> `ok`).
- Colab Runtime 1 untouched; all live audits & experiments run strictly in isolated Runtime 2 ([colab-runtime2-eval.ipynb](file:///c:/Users/It%20Zone/Desktop/Github/CaseGuard/notebooks/colab-runtime2-eval.ipynb)).
- Prompts are strictly versioned (`issue_extract_v1.py`, `evidence_gate_v1.py`, `answer_v3.py`).

## Verification & Evidence

- [x] **Stage 1–3 offline checks & `af284a7` regression gate:** `ruff check` (All checks passed), `ruff format --check` (`140` files already formatted), `pnpm lint && pnpm typecheck && pnpm test` (`apps/api` `82` passed, `apps/web` `229/229` passed), `eval.testset check` (`heldout.jsonl matches FROZEN.sha256` -> `ok`), and `25` targeted regression tests passing after `af284a7`.
- [x] **Stage 4 local Docker scratch-DB integration tests (`pgvector/pgvector:pg17` on `127.0.0.1:5439`):** Full `services/ai` Tier A + Tier B suite passed with `0` failures (`2` skipped).
- [x] **Stage 0.5 & Stage 5a Runtime 2 read-only audits & NLI `support_eval` (`b496779`, `eval-frozen-2` / `2026-11-28-4`, SHA-256 `1369afea326d4665...`):**
  - **Runtime 2 Hardware:** `NVIDIA L4` (`23,034 MiB` total VRAM, `22,564 MiB` free, driver `580.82.07`), `System RAM: 52.96 GiB`, `Disk free: 235.58 GiB`, `torch==2.15.0+cu132` (`cuda`), `197.84 / 200.0` Compute Units remaining after Stage 5a/5b.
  - **`corpus_audit.json`:** `corpus.documents = 56,658` (`9` statutes `kind='statute'`, `source_key='pakistan_code'`; `56,649` judgments: `462` (`0.82%`) full-text, `6,050` (`10.68%`) headnote-with-text, `50,137` (`88.50%`) metadata-only stubs), `corpus.chunks = 60,769` (`near_empty_chunks = 11`; chars `min = 14`, `median = 154.0`, `mean = 264.1`, `p95 = 1077.6`, `max = 3,136`), `missing_citation_judgments = 47,161`, `corpus.section_versions = 0`, `corpus.amendment_events = 0`, `corpus.graph_entities = 66,507`, `corpus.graph_edges = 12,724`, private case chunks = `0`.
  - **`graph_audit.json`:** Entities (`66,507`): `judgment = 66,132`, `section = 365`, `statute = 9`, `court = 1`. Edges (`12,724`): `CONNECTED_CASE = 9,470`, `CITES_SECTION = 1,988`, `CITES_JUDGMENT = 1,266`. Integrity: `duplicate_edges = 0`, `edges_missing_provenance = 0`, `metadata/unverified = 9,963`, `regex/unverified = 2,761`, `disconnected_entities = 50,261`, `unresolved_ref_entities = 9,526`. Traversal latency (`n = 20`): depth 1 `p50 = 0.81 ms`, `p95 = 2.43 ms`, `max = 2.47 ms`; depth 2 `p50 = 0.81 ms`, `p95 = 1.90 ms`, `max = 6.83 ms`.
  - **`nli_support_eval.txt` (`mDeBERTa-v3`, 46 pairs, `pass >= 0.7`, `fail >= 0.7`):** Overall `accuracy = 0.674`; `pass`: `precision = 1.000`, `recall = 0.667` (`n = 21`, `0` false passes); `uncertain`: `precision = 0.435`, `recall = 0.833` (`n = 12`); `fail`: `precision = 0.778`, `recall = 0.538` (`n = 13`).
- [x] **Stage 5b Mandatory `staging` vs `feature` B2 parity run (`dev.jsonl`):**
  - Deterministic retrieval (`--rewrite 0`, `78` rows, `70` answerable): **`70/70` (`100.0%`) exact rank match (`diffs = 0`)**.
  - Live NIM 12-row `PARITY_IDS` (`nvidia/nemotron-3.5-super-vl-120b-a12b`):
    - `staging` (`936d2d9`): `correct = 1.000`, `precision = 0.875`, `recall = 1.000`, `not-supp = 1.000`, `unans-decl = 1.000`, `unflagged = 2`, `gold-in-ctx = 1.000`, `p50 = 26,084 ms`, `p95 = 79,506 ms`.
    - `feature` (`b496779`): `correct = 0.917`, `precision = 0.812`, `recall = 0.900`, `not-supp = 0.917`, `unans-decl = 1.000`, `unflagged = 1`, `gold-in-ctx = 0.900`, `p50 = 27,851 ms`, `p95 = 70,338 ms` (caused by 1-row `rewrite-v1` LLM non-determinism on `dev-005`).
- [ ] **Stage 5c Controlled Exp. 1 + incremental B3 & GraphRAG A/B/C/D ablations (In progress on Runtime 2):**
  - **Completed on `incidents_dev.jsonl` (`7/7` DONE, `12` rows, `lang = en`):**
    - `B2` (`20261210T215218.296364Z-B2.json`): `correct = 0.500`, `precision = 0.273`, `recall = 0.350`, `not-supp = 0.833`, `unans-decl = 1.000`, `unflagged = 7`, `gold-in-ctx = 0.400`, `p50 = 59,666 ms`, `p95 = 82,673 ms`.
    - `B2+graph` (`20261210T220358.475918Z-B2+graph.json`): `correct = 0.500`, `precision = 0.213`, `recall = 0.350`, `not-supp = 1.000`, `unans-decl = 1.000`, `unflagged = 10`, `gold-in-ctx = 0.400`, `p50 = 61,070 ms`, `p95 = 104,272 ms`.
    - `B2+split` (`20261210T224235.069729Z-B2+split.json`, `af284a7`): `correct = 0.667`, `precision = 0.317`, `recall = 0.500`, `not-supp = 0.917`, `unans-decl = 1.000`, `unflagged = 4`, `gold-in-ctx = 0.600`, `p50 = 69,284 ms`, `p95 = 104,847 ms`.
    - `B2+issue` (`20261210T225513.033650Z-B2+issue.json`, `af284a7`): `correct = 0.500`, `precision = 0.122`, `recall = 0.350`, `not-supp = 1.000`, `unans-decl = 1.000`, `unflagged = 5`, `gold-in-ctx = 0.400`, `p50 = 79,880 ms`, `p95 = 187,398 ms`.
    - `B2+issue+split` (`20261210T231423.656519Z-B2+issue+split.json`, `af284a7`): `correct = 0.583`, `precision = 0.238`, `recall = 0.450`, `not-supp = 1.000`, `unans-decl = 1.000`, `unflagged = 6`, `gold-in-ctx = 0.500`, `p50 = 73,773 ms`, `p95 = 123,036 ms`.
    - `B3` (`20261210T232944.030648Z-B3.json`, `af284a7`): `correct = 0.667`, `precision = 0.326`, `recall = 0.450`, `not-supp = 1.000`, `unans-decl = 1.000`, `unflagged = 2`, `gold-in-ctx = 0.600`, `p50 = 117,788 ms`, `p95 = 201,481 ms`.
    - `B3+graph` (`20261210T235418.254656Z-B3+graph.json`, `af284a7`): `correct = 0.667`, `precision = 0.433`, `recall = 0.500`, `not-supp = 0.750`, `unans-decl = 1.000`, `unflagged = 1`, `gold-in-ctx = 0.667`, `p50 = 112,321 ms`, `p95 = 169,020 ms` (note: `inc-001` hit a transient `ERR` on generation token-budget exhaustion so `not-supp = 0.750` vs `1.000` in `B3`, yet overall `B3+graph` achieved highest `gold-in-ctx`, highest `precision`, and lowest `unflagged`).
  - **Completed on `graph_dev.jsonl` (`4/4` DONE, `10` rows, `lang = en`, `af284a7`):**
    - `B2` (`20261211T001645.656743Z-B2.json`): `correct = 0.600`, `precision = 0.101`, `recall = 0.600`, `not-supp = 0.900`, `unflagged = 12`, `gold-in-ctx = 0.600`, `p50 = 56,678 ms`, `p95 = 195,656 ms`.
    - `B2+graph` (`20261211T002927.654230Z-B2+graph.json`): `correct = 0.500`, `precision = 0.119`, `recall = 0.500`, `not-supp = 0.800`, `unflagged = 14`, `gold-in-ctx = 0.600`, `p50 = 67,671 ms`, `p95 = 153,337 ms`.
    - `B3`: **`correct = 0.700`, `precision = 0.382`, `recall = 0.700`, `not-supp = 0.900`, `unflagged = 4`, `gold-in-ctx = 0.700`**.
    - `B3+graph`: **`correct = 0.700`, `precision = 0.484`, `recall = 0.700`, `not-supp = 0.800`, `unflagged = 1`, `gold-in-ctx = 0.700`** (+10 pp `correct`/`recall`/`gold-in-ctx`, 4.8× `precision`, 92% fewer `unflagged` vs `B2`).
  - **Completed on `dev12` (`5/5` English arms) & Urdu `B3+graph-ur` (`4/4` rows):**
    - `B2+graph` (`af284a7`): `correct = 1.000`, `precision = 0.778`, `recall = 1.000`, `not-supp = 1.000`, `unans-decl = 1.000`, `unflagged = 3`, `gold-in-ctx = 1.000`.
    - `B3` (`af284a7`): `correct = 0.917`, `precision = 0.857`, `recall = 0.900`, `not-supp = 0.917`, `unans-decl = 1.000`, **`unflagged = 0`**, `gold-in-ctx = 1.000`.
    - `B3+graph` (`af284a7`): `correct = 0.917`, `precision = 0.808`, `recall = 0.900`, `not-supp = 0.917`, `unans-decl = 1.000`, `unflagged = 3`, `gold-in-ctx = 0.900`.
    - `B3+graph-ur` (`n = 4`, `0` errors): **`correct = 1.000`**, `precision = 0.714`, **`recall = 1.000`**, `not-supp = 1.000`, `unflagged = 2`, `gold-in-ctx = 1.000`.
  - **Empirical Takeaways (`incidents_dev.jsonl` & `graph_dev.jsonl`):** Split retrieval (`B2+split`) drives the retrieval gain (`gold-in-ctx` `0.400 -> 0.600`, `correct` `0.500 -> 0.667`, `recall` `0.350 -> 0.500`) at modest latency (`59,666 -> 69,284 ms` p50); the Evidence Quality Gate (`B3`) drives the safety/trust gain (`not-supp` `0.833 -> 1.000`, `unflagged` `7 -> 2`, `precision` `0.273 -> 0.326`) at higher reasoning-model latency; combined `B3+graph` achieved the top `gold-in-ctx`, top `precision`, and lowest `unflagged` (`1`) across both `incidents_dev.jsonl` and `graph_dev.jsonl`; issue extraction alone (`B2+issue`) left `gold-in-ctx = 0.400`, confirming split statute/judgment tracks are essential against `50,137` metadata-only judgment stubs.
  - **Remaining `[PENDING: Runtime 2 Step 4d & 3 ur/roman_ur retries]`:** Step 4d live cricket/bouncer demo (`b2.json` vs `b3_graph.json`), 3 HTTP-429-interrupted 4-row language runs (`B2-ur`, `B3+graph-roman_ur`, `B2-roman_ur`), Step 5 `p50`/`p95` summary latencies, and `/content/r2-results.zip`.
- [x] **Gate 2 P1 Frontend Interactive Knowledge Graph Explorer, Document Navigation & Research Hub Graph-Derived Evidence:**
  - OpenAPI contracts (`ai.v1.yaml`, `api.v1.yaml`, regenerated `@caseguard/contracts`), Express API `GET /sources/{sourceId}` passage query forwarding (`apps/api/src/routes/sources.ts`, `clients/ai.ts`, `clients/ai-schemas.ts`, `sources-unit.test.ts` `3/3`), interactive SVG `GraphExplorer` + `SourceViewer` + Research Hub `Graph-derived` provenance indicators (`en.json` & `ur.json`).
  - Verified: `pnpm lint`, `pnpm typecheck`, `pnpm test` (`apps/api`: `10` files / `85` passed; `apps/web`: `30/30` files / `241/241` tests passed incl. `rtl-classes` `2/2`, `graph-explorer` `8/8`, `research-graph-evidence` `4/4`, `precedents` `12/12`, `research-hub` `13/13`), `pnpm --filter ./apps/web run build` (`66/66` routes passed), `eval.testset check` (`heldout.jsonl matches FROZEN.sha256` -> `ok`).
- **Explicitly UNMEASURED (Category D):** `dev.jsonl` judgment recall without new annotation, `eval/testset/heldout.jsonl` (untouched/locked), curated `#314` amendments (`section_versions = 0` / `amendment_events = 0`), `RAGAS` (`null`), exact NIM free-tier USD cost (`null`), and 50-edge manual KG audit precision (exported, awaiting human adjudication).

## Reports Updated

- [evaluation_report.md](file:///c:/Users/It%20Zone/Desktop/Github/CaseGuard/docs/research-rd/evaluation_report.md)
- [knowledge_graph_evaluation.md](file:///c:/Users/It%20Zone/Desktop/Github/CaseGuard/docs/research-rd/knowledge_graph_evaluation.md)
- [dataset_quality_report.md](file:///c:/Users/It%20Zone/Desktop/Github/CaseGuard/docs/research-rd/dataset_quality_report.md)
- [knowledge_graph_audit.md](file:///c:/Users/It%20Zone/Desktop/Github/CaseGuard/docs/research-rd/knowledge_graph_audit.md)
- [model_inventory.md](file:///c:/Users/It%20Zone/Desktop/Github/CaseGuard/docs/research-rd/model_inventory.md)
- [make_presentation.md](file:///c:/Users/It%20Zone/Desktop/Github/CaseGuard/docs/research-rd/make_presentation.md)
