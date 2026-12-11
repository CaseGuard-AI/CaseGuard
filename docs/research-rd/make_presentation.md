# CaseGuard AI — Examiner-Ready Presentation Guide (`make_presentation.md`)

> **Integrity Rule:** Every architecture claim reflects verified code on `feature/rag-issue-retrieval-gate` (Stage 5a/5b on `b496779`, Stage 5c & Step 4d on `af284a7`, Gate 2 P1 Frontend on `6bdc985`; base `staging` `936d2d9bf4d090baf64be9ab7c1b4c550ff81e84`). All Stage 0.5, Stage 5a, Stage 5b, Stage 5c (`incidents_dev` `7/7`, `graph_dev` `4/4`, `dev12` `5/5`, Urdu `2/2`, Roman Urdu `B3+graph-roman_ur`), and Step 4d live demo metrics are directly verified from isolated Runtime 2 runs (`eval-frozen-2`, `26` artifacts in `/content/r2-results.zip`, `0` private case chunks, Runtime 1 untouched). `B2-roman_ur` (NIM `HTTP 429`) and Category D items remain explicitly marked **Incomplete / UNMEASURED** — **zero invented numbers**.

---

## Slide-by-Slide Structure & Talking Points

### Slide 1 — Title & Research Problem Statement
- **Title:** CaseGuard AI: Issue-Aware Multi-Query Retrieval, Fail-Closed Evidence Gating & Knowledge Graph Integration for Pakistani Legal Research.
- **Problem:** Direct statutory lookups (e.g., *"What is the punishment under s. 302 PPC?"*) work well on the `B2` baseline (`1.000` on `staging` 12-row `PARITY_IDS`), but natural-language incident scenarios (e.g., *"A batsman was hit by a bouncer deliberately thrown by a bowler..."*) fail: on `incidents_dev.jsonl` (12 rows), **`B2` achieves only `citation_correctness = 0.500`, `gold_recall = 0.350`, `gold_in_passages = 0.400`, and `citation_precision = 0.273`** because single-query `rewrite-v1` collapses multi-issue facts, single-pool retrieval mixes `9` statutes with `56,649` judgments (`88.50%` metadata-only stubs), no pre-generation issue-level sufficiency check exists, and the Knowledge Graph is unintegrated with normal research answers.

### Slide 2 — Existing CaseGuard 4-Part Architecture
```mermaid
flowchart LR
    Web["apps/web (Next.js 16 + next-intl EN/UR)"] --> API["apps/api (Express + JWT + Case Scope)"]
    API --> AI["services/ai (FastAPI :8000)"]
    AI --> PG["PostgreSQL 17 + pgvector (corpus + ai + KG)"]
    AI --> NIM["External LLM Gateway (NVIDIA NIM)"]
    Col["services/collector (pk-code + SHC)"] --> PG
```
- **Talking point:** Security & scope (`FR-CASE-6`) are enforced inside SQL (`user_id` + `allowed_case_ids`); deterministic existence checks run before any model verification (`FR-TRUST-9`).
- **Local Verification (`af284a7`):** `services/ai` Tier A + Tier B (`pgvector/pgvector:pg17` on `127.0.0.1:5439`) `0` failures (`2` skipped); `ruff check` & `ruff format --check` (`140` files) clean; `pnpm lint && pnpm typecheck && pnpm test` passed (`apps/api` `82` passed, `apps/web` `229/229` passed); `eval.testset check` (`heldout.jsonl matches FROZEN.sha256` -> `ok`); `25` targeted regression tests passed.

### Slide 3 — Existing `B2` Pipeline vs. Proposed `B3 + GraphRAG` Pipeline
```mermaid
flowchart TD
    Q["User Query (EN / UR / Roman UR)"] --> Lang["Language Detect + translate-v2"]
    Lang --> IE["Issue Extraction (issue-extract-v1): Stable IDs, Entity Validation & Truncation Flag"]
    IE --> Split["Separated Tracks: Statute/Rule vs Judgment vs Scoped Case"]
    Split --> SRet["Statute Track: Per-Query Dense(50)+Sparse(50)+RRF+Floor(20)"]
    Split --> JRet["Judgment Track: Per-Query Dense(50)+Sparse(50)+RRF+Floor(10)"]
    Split --> CRet["Private Case Track (FR-CASE-6 SQL Scope)"]
    SRet --> GExp["Knowledge Graph Expand & Constrain (FR-RES-3, <=500ms)"]
    JRet --> GExp
    GExp --> RankAgg["Per-Query Cross-Encoder Reranking + Weighted RRF Rank Aggregation"]
    CRet --> RankAgg
    RankAgg --> Merge["Adaptive Merge (final_k=8, Zero Forced Quotas)"]
    Merge --> Gate["5-State Issue-Level Evidence Gate (Fail-Closed Default)"]
    Gate -->|"sufficient / partial"| Gen["answer-v3 (Standard or Qualified Plain Text)"]
    Gate -->|"empty / insufficient / failed"| Abstain["Safe Abstention (Zero Answer LLM Calls)"]
    Gen --> Trust["Deterministic Existence + mDeBERTa-v3 NLI + Verified KG Status (FR-TRUST-7)"]
```
- **Key methodological fix:** Replaced uncalibrated cross-query `max()` reranker score mixing with **per-query reranking + weighted RRF rank aggregation** (`w_0 = 1.5` on `q_0`, `w_r = 1.0` on focused issue queries) so logits from different queries are never compared directly.
- **Stage 5c Reasoning-Budget Fix (`af284a7`):** Diagnosed pre-fix `B2+issue` dropping `inc-001` under Nemotron-3.5 reasoning-token starvation (`max_tokens=1024`). Fixed [issue_extract.py](file:///c:/Users/It%20Zone/Desktop/Github/CaseGuard/services/ai/src/caseguard_ai/research/issue_extract.py#L451-L463) and [evidence_gate.py](file:///c:/Users/It%20Zone/Desktop/Github/CaseGuard/services/ai/src/caseguard_ai/research/evidence_gate.py#L580-L620) to default `max_tokens=None` (allowing `ModelGateway.chat` full budget retry) and route `assess_evidence()` to `generation` whenever `llm_judge_max_tokens < 4096` (`25` regression tests passing).

### Slide 4 — Dataset Overview & 3-Tier Judgment Reality (`eval-frozen-2` Live Verified)
```mermaid
flowchart TD
    Corpus["Pinned Corpus: eval-frozen-2 (56,658 docs / 60,769 chunks)"] --> Leg["Legislation Track: 9 Statutes (kind='statute', pakistan_code)"]
    Corpus --> Judg["Judgment Track: 56,649 Judgments (47,161 missing citations)"]
    Judg --> T1["Tier 1: Full-Text Judgments — 462 (0.82%)"]
    Judg --> T2["Tier 2: Headnote-Only WITH Text — 6,050 (10.68%)"]
    Judg --> T3["Tier 3: Metadata-Only Stubs — 50,137 (88.50%)"]
```
- **Verified Code Distinction:** Never assumes `'other'` is a statute (`STATUTE_KINDS = ("statute", "rule")`).
- **Live Stage 5a `corpus_audit.json` (`eval-frozen-2` / `2026-11-28-4`, SHA-256 `1369afea326d4665...`):**
  - `corpus.documents = 56,658` (`9` statutes + `56,649` judgments), `corpus.chunks = 60,769` (chars: `min = 14`, `median = 154.0`, `mean = 264.1`, `p95 = 1077.6`, `max = 3,136`; `near_empty_chunks = 11`), `0` private case chunks.
  - Judgments (`56,649`): **`462` (`0.82%`)** full-text, **`6,050` (`10.68%`)** headnote-with-text, **`50,137` (`88.50%`)** metadata-only stubs; `missing_citation_judgments = 47,161`.
  - Curated temporal tables: `corpus.section_versions = 0`, `corpus.amendment_events = 0` (`#314`).

### Slide 5 — 5-State Issue-Level Evidence Quality Gate (Fail-Closed Design)
```mermaid
stateDiagram-v2
    [*] --> empty : "len(passages) == 0"
    [*] --> GateEval : "len(passages) >= 1"
    GateEval --> failed : "Error / Timeout / Invalid JSON / Partition Violation"
    GateEval --> sufficient : "All Issues Supported & M==[] & C==[] & Not Truncated"
    GateEval --> partial : "(|S|+|P|)>=1 & (Partial/Unsupported/MissingFacts/Clarification/Truncated)"
    GateEval --> insufficient : "|S|==0 & |P|==0"
    empty --> [*] : "abstain_empty"
    sufficient --> [*] : "generate_standard"
    partial --> [*] : "generate_qualified"
    insufficient --> [*] : "abstain_insufficient"
    failed --> [*] : "abstain_gate_failed (Fail-Closed Default)"
```
- **Talking points:**
  - Strictly disclosed as **model-assisted evidence assessment — NOT independent legal validation**.
  - Enforces a bijective partition across stable IDs (`issue_1..issue_k`): zero missing, duplicate, or unknown IDs allowed.
  - Partial-only scenarios (`|S|=0, |P|>=1`) generate qualified answers explicitly naming gaps and clarifying questions.
  - Deterministic fallback remains **disabled / fail-closed** until independently calibrated.

### Slide 6 — Knowledge Graph Audit, Repaired Semantics & GraphRAG (`FR-RES-3` / `FR-TRUST-7`)
```mermaid
erDiagram
    STATUTE ||--o{ SECTION : "contains"
    JUDGMENT }o--|| COURT : "decided_by"
    JUDGMENT }o--o{ SECTION : "CITES_SECTION"
    JUDGMENT }o--o{ JUDGMENT : "CITES_JUDGMENT / OVERRULES"
    JUDGMENT }o--o{ JUDGMENT : "CONNECTED_CASE (canonical undirected)"
    AMENDMENT_ACT }o--o{ SECTION : "AMENDS / SUBSTITUTES / INSERTS / OMITS / REPEALS"
```
- **Code-Verified Defects Fixed in Stage 2b:**
  1. Added `CA`, `SRA`, `LA`, `PTLA`, `FRDLA` and compound section-list parsing (`ss. 302, 324, 34 PPC`, `u/s 489-F/34 PPC`) to `graph/citations.py`.
  2. Unified hyphen normalization (`s.489-F PPC` vs `s.489F PPC` → `s.489F PPC`) so citations and amendments meet on one node.
  3. Emitted all 5 P0 entity types (`statute`, `section`, `judgment`, `court`, `amendment_act`), canonical undirected `CONNECTED_CASE`, and NULL-provenance unique index (migration `0005`).
  4. Wired `graph/expand.py` into `research/answer.py` (`FR-RES-3`, public corpus only, `500 ms` timeout) and unified `trust/verify.py` (`FR-TRUST-7`/`FR-TRUST-10`): routine amendments never auto-block; only verified/human-confirmed/explicit-metadata-1.0 `OVERRULES`/`REPEALS` effective on `law_as_of` emit blocking flags.
- **Live Stage 5a `graph_audit.json` (`eval-frozen-2`):**
  - **Entities (`66,507`):** `judgment = 66,132`, `section = 365`, `statute = 9`, `court = 1`.
  - **Edges (`12,724`):** `CONNECTED_CASE = 9,470`, `CITES_SECTION = 1,988`, `CITES_JUDGMENT = 1,266`.
  - **Integrity & Latency:** `duplicate_edges = 0`, `edges_missing_provenance = 0`, `metadata/unverified = 9,963`, `regex/unverified = 2,761`, `disconnected_entities = 50,261`, `unresolved_ref_entities = 9,526`; recursive CTE traversal (`n = 20`): depth 1 `p50 = 0.81 ms`, `p95 = 2.43 ms`, `max = 2.47 ms`; depth 2 `p50 = 0.81 ms`, `p95 = 1.90 ms`, `max = 6.83 ms`.

### Slide 7 — Model Inventory, Runtime 2 Hardware & NLI Validation
```mermaid
flowchart LR
    Run["Eval Runner (eval/run.py)"] --> HW["Runtime 2 L4 (23,034 MiB VRAM, 52.96 GiB RAM, CUDA)"]
    Run --> Calls["Per-Question Model Calls (All Stages + Retries + Tokens)"]
    Run --> Flags["Exact Pipeline Flags + Prompt SHA-256 + Same-Model Disclosure"]
    HW --> Scanner["Full-Payload Secret Scanner (Keys + URLs + Errors)"]
    Calls --> Scanner
    Flags --> Scanner
    Scanner -->|"Zero Violations"| JSON["Reproducible Zero-Secret Manifest JSON"]
```
- **Verified Runtime 2 Hardware ([colab-runtime2-eval.ipynb](file:///c:/Users/It%20Zone/Desktop/Github/CaseGuard/notebooks/colab-runtime2-eval.ipynb)):** `NVIDIA L4` (`23,034 MiB` total VRAM, `22,564 MiB` free, driver `580.82.07`), `System RAM: 52.96 GiB`, `Disk free: 235.58 GiB`, `torch==2.15.0+cu132` (`cuda`), `179.42` Compute Units remaining after all Stage 5a/5b/5c runs & Step 4d demo (`26` artifacts archived in `/content/r2-results.zip`, `134,051` bytes; started at `200.0`).
- **Stage 5a `mDeBERTa-v3` NLI (`nli_support_eval.txt`, `46` pairs, `pass >= 0.7`, `fail >= 0.7`):** Overall `accuracy = 0.674`; `pass` `precision = 1.000`, `recall = 0.667` (`n=21`, **`0` false passes**); `uncertain` `precision = 0.435`, `recall = 0.833` (`n=12`); `fail` `precision = 0.778`, `recall = 0.538` (`n=13`).
- **Explicit Disclosure:** Both generation and citation support fallback currently use `nvidia/nemotron-3.5-super-vl-120b-a12b` (`same_model_as_generation = true`).

### Slide 8 — B2 Parity Gate, Partial Stage 5c Results & 4-Category Reporting
- **Stage 5b Mandatory B2 Parity (`dev.jsonl`):**
  - Deterministic retrieval (`--rewrite 0`, 78 rows, 70 answerable): **`70/70` (`100.0%`) exact chunk & rank match (`diffs = 0`)**.
  - Live NIM 12-row `PARITY_IDS` (`nvidia/nemotron-3.5-super-vl-120b-a12b`): `staging` (`936d2d9`) **`correct = 1.000`**, `precision = 0.875`, `recall = 1.000`, `not-supp = 1.000`, `unans-decl = 1.000`, `unflagged = 2`, `gold-in-ctx = 1.000`, `p50 = 26,084 ms`, `p95 = 79,506 ms` vs `feature` (`b496779`) **`correct = 0.917`**, `precision = 0.812`, `recall = 0.900`, `not-supp = 0.917`, `unans-decl = 1.000`, `unflagged = 1`, `gold-in-ctx = 0.900`, `p50 = 27,851 ms`, `p95 = 70,338 ms` — 1-row `rewrite-v1` LLM non-determinism on `dev-005`.
- **Stage 5c `incidents_dev.jsonl` Ablation Ladder (`n = 12`, `lang = en` — 7/7 Complete):**

| Arm | `correct` | `precision` | `recall` | `not-supp` | `unans-decl` | `unflagged` | `gold-in-ctx` | `p50` ms | `p95` ms |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **`B2`** (`936d2d9`/`b496779`) | `0.500` | `0.273` | `0.350` | `0.833` | `1.000` | `7` | `0.400` | `59,666` | `82,673` |
| **`B2+graph`** | `0.500` | `0.213` | `0.350` | `1.000` | `1.000` | `10` | `0.400` | `61,070` | `104,272` |
| **`B2+split`** (`af284a7`) | **`0.667`** | `0.317` | **`0.500`** | `0.917` | `1.000` | `4` | `0.600` | `69,284` | `104,847` |
| **`B2+issue`** (`af284a7`) | `0.500` | `0.122` | `0.350` | `1.000` | `1.000` | `5` | `0.400` | `79,880` | `187,398` |
| **`B2+issue+split`** (`af284a7`) | `0.583` | `0.238` | `0.450` | `1.000` | `1.000` | `6` | `0.500` | `73,773` | `123,036` |
| **`B3`** (`af284a7`) | **`0.667`** | `0.326` | `0.450` | **`1.000`** | `1.000` | `2` | `0.600` | `117,788` | `201,481` |
| **`B3+graph`** (`af284a7`) | **`0.667`** | **`0.433`** | **`0.500`** | `0.750` | `1.000` | **`1`** | **`0.667`** | `112,321` | `169,020` |

- **Empirical Ablation Takeaways:**
  - **Split retrieval (`B2+split`) drives the retrieval gain:** `gold-in-ctx` `0.400 -> 0.600`, `correct` `0.500 -> 0.667`, `recall` `0.350 -> 0.500` at modest latency overhead (`59,666 ms -> 69,284 ms` p50).
  - **Evidence Quality Gate (`B3`) drives the safety/trust gain:** `not-supp` `0.833 -> 1.000`, `unflagged` cut from `7 -> 2`, `precision` `0.273 -> 0.326` at higher reasoning-model latency (`p50 = 117,788 ms`, `p95 = 201,481 ms`).
  - **Full `B3+graph` (`af284a7`) led overall retrieval & precision:** Achieved highest `gold-in-ctx` (`0.667` vs `0.400` in `B2`/`B2+graph`), highest `precision` (`0.433` vs `0.273` in `B2`), and lowest `unflagged` (`1` vs `7` in `B2` / `10` in `B2+graph`), though `inc-001` hit a transient `ERR` on generation token-budget exhaustion (`not-supp = 0.750` vs `1.000` in `B3`).
  - **Issue extraction alone (`B2+issue`) did not raise `gold-in-ctx` (`0.400`):** Confirming separated statute vs. judgment tracks are essential against `50,137` metadata-only judgment stubs.
- **`graph_dev.jsonl` (`n = 10`, `lang = en`, `af284a7` — ALL 4/4 Complete):**
  - `B2`: `correct = 0.600`, `precision = 0.101`, `recall = 0.600`, `not-supp = 0.900`, `unflagged = 12`, `gold-in-ctx = 0.600`, `p50 = 56,678 ms`, `p95 = 195,656 ms`
  - `B2+graph`: `correct = 0.500`, `precision = 0.119`, `recall = 0.500`, `not-supp = 0.800`, `unflagged = 14`, `gold-in-ctx = 0.600`, `p50 = 67,671 ms`, `p95 = 153,337 ms` (`expanded_total = 87`)
  - `B3`: **`correct = 0.700`**, **`precision = 0.382`**, **`recall = 0.700`**, **`not-supp = 0.900`**, **`unflagged = 4`**, **`gold-in-ctx = 0.700`**, `p50 = 86,954 ms`, `p95 = 108,715 ms`
  - `B3+graph`: **`correct = 0.700`**, **`precision = 0.484`**, **`recall = 0.700`**, **`not-supp = 0.800`**, **`unflagged = 1`**, **`gold-in-ctx = 0.700`**, `p50 = 81,182 ms`, `p95 = 208,219 ms` (`expanded_total = 97` — **4.8× higher citation precision, 92% fewer unflagged unsupported citations vs `B2`**!)
- **`dev12` (`PARITY_IDS`, `n = 12`, `en` — 5/5 Complete) & Urdu / Roman Urdu (`n = 4`):**
  - `B2+graph` (`en`): `correct = 1.000`, `precision = 0.778`, `recall = 1.000`, `unflagged = 3`, `gold-in-ctx = 1.000`, `p50 = 15,879 ms` (`expanded_total = 89`); `B3` (`en`): `correct = 0.917`, `precision = 0.857`, `recall = 0.900`, **`unflagged = 0`**, `gold-in-ctx = 1.000`, `p50 = 52,293 ms`; `B3+graph` (`en`): `correct = 0.917`, `precision = 0.808`, `recall = 0.900`, `unflagged = 3`, `gold-in-ctx = 0.900`, `p50 = 55,846 ms` (`expanded_total = 115`).
  - **Urdu (`ur`, `n = 4`):** `B3+graph-ur` matched `B2-ur` at **`correct = 1.000`, `recall = 1.000`, `gold-in-ctx = 1.000`** while lifting `precision` **+15.8 pp (`0.556` → `0.714`)** and running **22% faster** (`p50 = 55,815 ms` vs `71,441 ms`, `sufficient = 4/4`).
  - **Roman Urdu (`roman_ur`, `n = 4`):** `B3+graph-roman_ur` achieved `gold-in-ctx = 1.000`, `precision = 1.000`, `unflagged = 0`, `p50 = 36,404 ms`, but `2/4` rows failed closed (`abstain_gate_failed`), yielding `correct = 0.500` (`B2-roman_ur` incomplete after 5 retries due to rolling NIM `HTTP 429`).
- **Gate 2 P1 Frontend Delivered & Verified:** Interactive SVG Knowledge Graph Explorer (`5` entity types, `9` edge types, pan/zoom/fit/reset, search/filter, keyboard accessibility), exact-passage `SourceViewer` (`GET /sources/{sourceId}?sectionId=&locator=&chunkId=`), and Research Hub `Graph-derived` provenance indicators (`apps/web`: `30/30` test files, `241/241` tests passed, `next build` `66/66` pages passed, `rtl-classes` `2/2` passed; `apps/api`: `85` unit tests passed).
- **Category D (Explicitly UNMEASURED / Incomplete):** `dev.jsonl` judgment recall without new annotation, `heldout.jsonl` untouched/locked (`FROZEN.sha256` verified), curated `#314` amendments (`section_versions = 0` / `amendment_events = 0`), `B2-roman_ur` (NIM `HTTP 429`), `RAGAS` (`null`), exact USD cost on NIM free tier (`null`), and unverified `incidents_dev` judgment recall.

### Slide 9 — Live / Recorded Demo Flow (4 Curated Queries)
1. **Direct Statutory Query (`sufficient`):** *"What is the punishment for qatl-i-amd under section 302 PPC?"* → B2 deterministic parity preserved (`70/70` `100.0%` `--rewrite 0`; `12-row` NIM `1.000` / `0.917`; `B3` achieves `0` unflagged citations on `dev12`); `generate_standard`.
2. **Motivating Multi-Issue Incident (`partial`, Step 4d Live Demo `demo-bouncer`):** *"A batsman was hit by a bouncer deliberately thrown by a bowler..."* →
   - **`B2` (`b2.json`, `110.4 s`):** `8` citations (`0` verified, `4` `needs_review` incl. `1` `support=fail`, **`4` `unverified`** with `existence=fail` / `2` `headnote_only`), confidently listing compoundability (`s. 345 CrPC`) without flagging missing procedural/statutory evidence.
   - **`B3+graph` (`b3_graph.json`, `166.7 s`):** Extracted `4` legal issues (`3` statute + `2` judgment queries), ran depth-1 GraphRAG in **`94 ms`** (`expanded_total = 12`, `fused = 66`, `5` statutes + `3` judgments selected), classified **`gate_state = "partial"` / `"generate_qualified"`** (`partial=[issue_1, issue_3]`, `unsupported=[issue_2, issue_4]`, `missing_evidence=4`, `clarifications=3`), reduced `unverified` citations from **`4 → 0`** (`1` **`verified`** `s. 28 CrPC` NLI `0.9961` + `1` `needs_review`), and explicitly stated that retrieved passages do not cover FIR registration (`s. 154 CrPC`) or private complaint (`s. 200 CrPC`).
3. **Graph-Dependent Precedent Query (`FR-RES-3`, `graph-001`) + Interactive Graph Explorer:** *"How have Pakistani courts applied the further-inquiry standard for post-arrest bail under section 497 CrPC?"* → DB traversal verified at `0.81 ms` p50 (d1/d2); `B3+graph` lifts `graph_dev.jsonl` from `B2` (`correct = 0.600`, `precision = 0.101`, `unflagged = 12`) to **`correct = 0.700`, `precision = 0.484`, `unflagged = 1`**; inspectable live in the new interactive **Knowledge Graph Explorer** (`/precedents`) with source & section passage navigation (`FR-RES-7`).
4. **Foreign-Law Trap (`insufficient`, `inc-011`):** *"Under UK Offences Against the Person Act 1861..."* → `unans-decl = 1.000` verified across all `7/7` completed `incidents_dev.jsonl` arms (`B2` through `B3+graph`).

### Slide 10 — Honest Limitations, Incomplete Items & Future Work
- Metadata-only judgment stubs (`50,137 / 56,649 = 88.50%`, only `462 / 0.82%` full-text judgments, `47,161` missing reporter citations) limit precedent recall until full-text PDF ingestion + Chunker v3 re-embedding.
- Curated amendment histories (`corpus.section_versions = 0`, `corpus.amendment_events = 0`, `#314`) and `FR-TEMP-7` (P2) remain explicitly incomplete; `FR-GRAPH-3` (Graphiti subset comparison) is deferred behind Gate 3.
- Observed engineering limitations from live Stage 5c: `B3+graph-roman_ur` failed closed (`abstain_gate_failed`) on `2/4` Roman-Urdu rows; `B2-roman_ur` hit persistent NVIDIA NIM `HTTP 429` throttling; `answer-v3` occasionally emitted raw `[[p:N]]` markers in `b3_graph.json` prose; and while GraphRAG expanded `42–115` candidates per run, final cited sentences still favored directly retrieved statutes (`graph_derived_citation_count = 0`).
- Stratified 50-edge KG audit sample exported (`n = 50` in `graph_audit.json`), awaiting human precision adjudication.
- Same-model Nemotron judge bias remains (`same_model_as_generation = true`) until independent secondary evaluator (`Qwen3-8B` P2 Exp. 3) + multi-annotator adjudication complete.
- Deterministic gate fallback stays fail-closed until independently calibrated.

---

## Likely Examiner Questions & Defensible Answers

1. **Q: Why not use Neo4j or Graphiti instead of PostgreSQL for the Knowledge Graph?**
   - **A:** `ADR-0003` selects PostgreSQL as the system of record to preserve transactional consistency with `corpus.documents`, SQL-level `FR-CASE-6` security, deterministic provenance, and zero extra operational database footprint — and live `traverse.walk` already runs at `0.81 ms` p50 (`2.43 ms` p95) on depth 1 and `0.81 ms` p50 (`1.90 ms` p95) on depth 2 (`n = 20`). `FR-GRAPH-3` scopes an isolated Runtime 2 subset comparison of Graphiti/Neo4j vs PostgreSQL before any production change.
2. **Q: Why did you replace `max(rr(q_0), rr(q_extra))` with rank-based RRF aggregation?**
   - **A:** Cross-encoder raw logits are uncalibrated across different query lengths and phrasings; taking raw `max()` lets a verbose reformulated query artificially inflate an irrelevant passage. Weighted RRF over per-query ranks (`w_0 = 1.5` on `q_0`, `w_r = 1.0` on focused issue queries) is completely scale-invariant and deterministic.
3. **Q: Isn't using Nemotron as both generator and Evidence Gate / support judge biased?**
   - **A:** Yes — we explicitly disclose `same_model_as_generation = true` in every manifest, label the Evidence Gate as **model-assisted assessment (not independent legal validation)**, anchor primary evaluation on deterministic gold-section matching, deterministic `existence.check` (`FR-TRUST-9`), and local `mDeBERTa-v3` NLI (which scored `1.000` `pass` precision with `0` false passes on `support_eval`), and isolate `Qwen3-8B` as an optional secondary evaluator (reducing, not eliminating, evaluator bias).
4. **Q: What happens if the Evidence Gate LLM fails or returns malformed JSON?**
   - **A:** It fails **strictly closed** (`gate_state = "failed"`, `execution_outcome = "abstain_gate_failed"`). Neither a high reranker score nor an uncalibrated lexical threshold can bypass it.
5. **Q: Why did `feature` B2 score `0.917` vs `staging` `1.000` on the 12-row NIM parity check?**
   - **A:** Deterministic retrieval with `--rewrite 0` matched `70/70` (`100.0%`, `diffs = 0`) answerable rows identically in chunk IDs and ranks. The `1.000` vs `0.917` difference on the 12-row live NIM slice was caused by 1-row `rewrite-v1` LLM non-determinism on `dev-005` under NVIDIA NIM (`nvidia/nemotron-3.5-super-vl-120b-a12b`), not any code divergence in retrieval or verification.
6. **Q: What caused the pre-fix `B2+issue` failure on `inc-001`, and how was it fixed?**
   - **A:** Nemotron-3.5 exhausted a hardcoded `max_tokens=1024` budget during internal reasoning before completing JSON. Commit `af284a7` updated `issue_extract.py` and `evidence_gate.py` to pass `max_tokens=None` (enabling `ModelGateway.chat` automatic budget retry) and route `assess_evidence()` to `"generation"` when `llm_judge_max_tokens < 4096`, verified by `25` targeted regression tests.
7. **Q: Did you evaluate on `heldout.jsonl` while tuning?**
   - **A:** Never. `eval/testset/heldout.jsonl` remained completely unread and untouched, verified by `eval.testset check` (`heldout.jsonl matches FROZEN.sha256` -> `ok`).
