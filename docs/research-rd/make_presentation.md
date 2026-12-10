# CaseGuard AI — Examiner-Ready Presentation Guide (`make_presentation.md`)

> **Integrity Rule:** Every architecture claim below reflects verified code on `feature/rag-issue-retrieval-gate`. All live corpus statistics, B2 parity metrics, and Exp. 1 / GraphRAG evaluation numbers remain explicitly marked **`PENDING RUNTIME 2 EXECUTION`** until populated directly from verified zero-secret JSON manifests — **zero invented numbers**.

---

## Slide-by-Slide Structure & Talking Points

### Slide 1 — Title & Research Problem Statement
- **Title:** CaseGuard AI: Issue-Aware Multi-Query Retrieval, Fail-Closed Evidence Gating & Knowledge Graph Integration for Pakistani Legal Research.
- **Problem:** Direct statutory lookups (e.g., *"What is the punishment under s. 302 PPC?"*) work well on the existing `B2` baseline, but natural-language incident scenarios (e.g., *"A batsman was hit by a bouncer deliberately thrown by a bowler..."*) fail because single-query rewrites collapse multi-issue facts, single-pool retrieval mixes ~9 statutes with ~56.6k mostly stub judgments, no pre-generation issue-level sufficiency check exists, and the Knowledge Graph is unintegrated with normal research answers.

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

### Slide 3 — Existing `B2` Pipeline vs. Proposed `B3 + GraphRAG` Pipeline
```mermaid
flowchart TD
    Q["User Query (EN / UR / Roman UR)"] --> Lang["Language Detect + translate-v2"]
    Lang --> IE["Issue Extraction (issue-extract-v1)<br/>Stable IDs + Entity Validation + Truncation Flag"]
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

### Slide 4 — Dataset Overview & 3-Tier Judgment Reality
```mermaid
flowchart TD
    Corpus["Pinned Corpus Snapshot: eval-frozen-2 (Runtime 2 Verified)"] --> Leg["Legislation Track: STATUTE_KINDS = ('statute', 'rule')"]
    Corpus --> Judg["Judgment Track: JUDGMENT_KINDS = ('judgment',)"]
    Judg --> T1["Tier 1: Full-Text Judgments (headnote_only = false)"]
    Judg --> T2["Tier 2: Headnote-Only WITH Headnote Text"]
    Judg --> T3["Tier 3: Metadata-Only Stubs (No Headnote Text)"]
```
- **Verified Code Distinction:** Never assumes `'other'` is a statute (`STATUTE_KINDS = ("statute", "rule")`).
- **Live Counts (`corpus_audit.json`):** `PENDING RUNTIME 2 EXECUTION` *(Historical artifact reference only, unverified live: 56,658 docs / 60,769 chunks; ~88.5% metadata-only stubs).*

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

### Slide 7 — Model Inventory & Zero-Secret Evaluation Manifest v2
```mermaid
flowchart LR
    Run["Eval Runner (eval/run.py)"] --> HW["Dynamic Hardware Snapshot (GPU/VRAM/CUDA/RAM)"]
    Run --> Calls["Per-Question Model Calls (All Stages + Retries + Tokens)"]
    Run --> Flags["Exact Pipeline Flags + Prompt SHA-256 + Same-Model Disclosure"]
    HW --> Scanner["Full-Payload Secret Scanner (Keys + URLs + Errors)"]
    Calls --> Scanner
    Flags --> Scanner
    Scanner -->|"Zero Violations"| JSON["Reproducible Zero-Secret Manifest JSON"]
```
- **Explicit Disclosure:** Both generation and citation support fallback currently use `nvidia/nemotron-3.5-super-vl-120b-a12b` (`same_model_as_generation = true`).

### Slide 8 — Controlled Evaluation Design & 4-Category Metrics
- **Mandatory Parity Gate:** Untouched `staging` B2 vs `feature` B2 on identical Runtime 2 corpus/provider/`temp=0.0`.
- **Incremental Ablations:** `B2` → `B2+graph` → `B2+issue` (C1) → `B2+split` (C2) → `B2+issue+split` (C3) → `B3` (C4) → `B3+graph` (D).
- **Strict 4-Category Reporting:**
  - *Category A (Existing Statute Gold, `dev.jsonl` 78 rows):* `PENDING RUNTIME 2 EXECUTION`.
  - *Category B (Independent Manual Annotations, `incidents_dev.jsonl`, `graph_dev.jsonl`, 50-edge KG audit):* `PENDING RUNTIME 2 EXECUTION`.
  - *Category C (Descriptive Only — Latency, Tokens, Passage Counts, Gate States):* `PENDING RUNTIME 2 EXECUTION`.
  - *Category D (Explicitly Unmeasured):* Judgment retrieval quality on `dev.jsonl` (0 judgment gold); `heldout.jsonl` (frozen & untouched); `RAGAS` (`null`); live `as_of` accuracy (0 curated prod rows `#314`); exact USD cost on NIM free tier (`null`).

### Slide 9 — Live / Recorded Demo Flow (4 Curated Queries)
1. **Direct Statutory Query (`sufficient`):** *"What is the punishment for qatl-i-amd under section 302 PPC?"* → B2 parity preserved; `generate_standard`.
2. **Motivating Multi-Issue Incident (`partial`):** *"A batsman was hit by a bouncer deliberately thrown by a bowler..."* → Issue extraction + split retrieval + qualified answer naming missing injury severity/intent facts & clarifying questions.
3. **Graph-Dependent Precedent Query (`FR-RES-3`):** *"How have Pakistani courts applied the further-inquiry standard for post-arrest bail under section 497 CrPC?"* → Graph expansion adds citing judgments with explicit `graphProvenance`.
4. **Foreign-Law Trap (`insufficient`):** *"Under UK Offences Against the Person Act 1861..."* → Gate short-circuits Answer LLM (`abstain_insufficient`), zero hallucinated Pakistani citations.

### Slide 10 — Honest Limitations, Incomplete Items & Future Work
- Metadata-only judgment stubs (~88.5% historical) limit precedent recall until full-text PDF ingestion + Chunker v3 re-embedding.
- Live curated amendment histories (`#314`) and `FR-TEMP-7` (P2) remain explicitly incomplete.
- Same-model Nemotron judge bias remains until independent secondary evaluator (`Qwen3-8B` P2 Exp. 3) + multi-annotator adjudication complete.
- Deterministic gate fallback stays fail-closed until independently calibrated.

---

## Likely Examiner Questions & Defensible Answers

1. **Q: Why not use Neo4j or Graphiti instead of PostgreSQL for the Knowledge Graph?**
   - **A:** `ADR-0003` selects PostgreSQL as the system of record to preserve transactional consistency with `corpus.documents`, SQL-level `FR-CASE-6` security, deterministic provenance, and zero extra operational database footprint. `FR-GRAPH-3` scopes an isolated Runtime 2 subset comparison of Graphiti/Neo4j vs PostgreSQL before any production change.
2. **Q: Why did you replace `max(rr(q_0), rr(q_extra))` with rank-based RRF aggregation?**
   - **A:** Cross-encoder raw logits are uncalibrated across different query lengths and phrasings; taking raw `max()` lets a verbose reformulated query artificially inflate an irrelevant passage. Weighted RRF over per-query ranks (`w_0 = 1.5` on `q_0`, `w_r = 1.0` on focused issue queries) is completely scale-invariant and deterministic.
3. **Q: Isn't using Nemotron as both generator and Evidence Gate / support judge biased?**
   - **A:** Yes — we explicitly disclose `same_model_as_generation = true` in every manifest, label the Evidence Gate as **model-assisted assessment (not independent legal validation)**, anchor primary evaluation on deterministic gold-section matching, deterministic `existence.check` (`FR-TRUST-9`), and local `mDeBERTa-v3` NLI, and isolate `Qwen3-8B` as an optional secondary evaluator (reducing, not eliminating, evaluator bias).
4. **Q: What happens if the Evidence Gate LLM fails or returns malformed JSON?**
   - **A:** It fails **strictly closed** (`gate_state = "failed"`, `execution_outcome = "abstain_gate_failed"`). Neither a high reranker score nor an uncalibrated lexical threshold can bypass it.
5. **Q: Did you evaluate on `heldout.jsonl` while tuning?**
   - **A:** Never. `eval/testset/heldout.jsonl` remained completely unread and untouched, verified by `FROZEN.sha256`.
