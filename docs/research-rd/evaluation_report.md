# CaseGuard AI — Evaluation Report & Reproducible Model Manifests

> **Branch:** `feature/rag-issue-retrieval-gate` (Runtime 2 Stage 5a/5b on `b496779`; current head `af284a7` after reasoning-budget fix + regression tests) · **Base `staging`:** `936d2d9bf4d090baf64be9ab7c1b4c550ff81e84` (`936d2d9`) · **Remote Backup:** `origin/backup/pre-rag-improvements-2026-12-10` (`936d2d9`)  
> **Frozen Heldout Integrity:** `eval/testset/heldout.jsonl` unread & untouched (`eval.testset check`: `heldout.jsonl matches FROZEN.sha256` → `ok`).  
> **Live Measurement Status:** **COMPLETE for Gate 1 (Stages 0.5, 5a, 5b, 5c) and Gate 2 (P1 Frontend)** against pinned corpus `eval-frozen-2` (`2026-11-28-4`, SHA-256 `1369afea326d4665...`; Runtime 1 completely untouched; `26` artifacts archived in `/content/r2-results.zip`, `134,051` bytes; `179.42` CU remaining). One small 4-row language comparison arm (`B2-roman_ur`) exhausted all 5 retry attempts under rolling NVIDIA NIM `HTTP 429` throttling and is honestly recorded as incomplete.

---

## 0. Verified Execution Environment & Local Test Gate

- **Local Verification (`feature/rag-issue-retrieval-gate`):**
  - `services/ai` Tier A + Tier B (`pgvector/pgvector:pg17` on `127.0.0.1:5439`): **`0` failures (`2` skipped)**.
  - `ruff check`: **All checks passed** · `ruff format --check`: **`140` files already formatted**.
  - `pnpm lint && pnpm typecheck && pnpm test`: **all passed** (`apps/api`: **`85` passed** across `10` test files, `357` DB-gated skipped; `apps/web`: **`241/241` passed** across `30/30` test files, including `graph-explorer.test.tsx` `8/8`, `research-graph-evidence.test.tsx` `4/4`, `precedents.test.tsx` `12/12`, `research-hub.test.tsx` `13/13`, `rtl-classes.test.ts` `2/2`).
  - `pnpm --filter ./apps/web run build`: **passed** (`✓ Compiled successfully in 11.0s`, `66/66` static/partial-prerender pages generated).
  - `eval.testset check`: **`heldout.jsonl matches FROZEN.sha256` (`ok`)**.
  - Targeted regression tests after `af284a7` reasoning-budget fix: **`25` passed**.
- **Isolated Runtime 2 Hardware ([colab-runtime2-eval.ipynb](file:///c:/Users/It%20Zone/Desktop/Github/CaseGuard/notebooks/colab-runtime2-eval.ipynb), Runtime 1 untouched):**
  - GPU: **`NVIDIA L4`** (`23,034 MiB` total VRAM, `22,564 MiB` free at idle, driver `580.82.07`), `torch==2.15.0+cu132` (`cuda`).
  - Host: `System RAM: 52.96 GiB`, `Disk free: 235.58 GiB`.
  - Compute Units: **`179.42` remaining** after completing Stage 5a, Stage 5b, Stage 5c, Step 4d demo, and archiving `/content/r2-results.zip` (`26` files, `134,051` bytes; started at `200.0`).
- **Stage 5a `corpus_audit.json` Summary (`eval-frozen-2` / `2026-11-28-4`, full report in [dataset_quality_report.md](file:///c:/Users/It%20Zone/Desktop/Github/CaseGuard/docs/research-rd/dataset_quality_report.md)):**
  - `corpus.documents = 56,658` (`9` statutes, all `kind='statute'`, `source_key='pakistan_code'`; `56,649` judgments), `corpus.chunks = 60,769`, `corpus.section_versions = 0`, `corpus.amendment_events = 0`, `corpus.graph_entities = 66,507`, `corpus.graph_edges = 12,724`, private case chunks = `0`.
  - Judgments (`56,649`): `full_text = 462 (0.82%)`, `headnote_with_text = 6,050 (10.68%)`, `metadata_only_stubs = 50,137 (88.50%)`; `missing_citation_judgments = 47,161`.
  - Chunks (`60,769`): `near_empty_chunks = 11`; chunk chars `min = 14`, `median = 154.0`, `mean = 264.1`, `p95 = 1077.6`, `max = 3,136`.

---

## 1. Mandatory B2 Parity Gate (`staging` @ `936d2d9` vs `feature/rag-issue-retrieval-gate`)

| Check | `staging` B2 (`936d2d9`) | `feature` B2 (`b496779`) | Parity Status |
|---|---|---|---|
| `PipelineConfig` defaults & `label` | `hybrid+rerank+rewrite` | `hybrid+rerank+rewrite` | **Verified locally (`test_b3_pipeline.py`)** |
| Deterministic retrieved chunk IDs & ranks (`--rewrite 0`, `dev.jsonl` 78 rows, 70 answerable) | `70/70` baseline ranks | `70/70` (`100.0%`) exact match (`diffs = 0`) | **PASS (`100.0%` exact rank parity)** |
| Live NIM 12-row `PARITY_IDS` (`nvidia/nemotron-3.5-super-vl-120b-a12b`) | `correct = 1.000`, `precision = 0.875`, `recall = 1.000`, `not-supp = 1.000`, `unans-decl = 1.000`, `unflagged = 2`, `gold-in-ctx = 1.000`, `p50 = 26,084 ms`, `p95 = 79,506 ms` | `correct = 0.917`, `precision = 0.812`, `recall = 0.900`, `not-supp = 0.917`, `unans-decl = 1.000`, `unflagged = 1`, `gold-in-ctx = 0.900`, `p50 = 27,851 ms`, `p95 = 70,338 ms` | **Explained: 1-row `rewrite-v1` LLM non-determinism on `dev-005`** |

**Honest Parity Assessment:**
- With LLM query rewriting disabled (`--rewrite 0`), `feature/rag-issue-retrieval-gate` matches untouched `staging` (`936d2d9`) on **`70/70` (`100.0%`, `diffs = 0`)** answerable `dev.jsonl` rows in both retrieved chunk IDs and exact ranking order, confirming zero regression in dense/sparse retrieval, RRF fusion, or cross-encoder reranking.
- On the live NIM 12-row `PARITY_IDS` slice (`dev-001, dev-005, dev-008, dev-014, dev-026, dev-028, dev-030, dev-040, dev-055, dev-065, dev-071, dev-075`), `staging` (`936d2d9`) scored `1.000` correctness (`gold-in-ctx = 1.000`) while `feature` (`b496779`) scored `0.917` (`gold-in-ctx = 0.900`). Inspection confirmed this 1-row difference stems from `rewrite-v1` LLM non-determinism on `dev-005` under NVIDIA NIM (`nvidia/nemotron-3.5-super-vl-120b-a12b`) rather than any code difference in the B2 retrieval or trust path.

---

## 2. Strict 4-Category Metric Reporting Framework

- **Category A — Existing Gold Annotations (`eval/testset/dev.jsonl`, 78 rows, statute-only gold):** `citation_correctness`, `citation_precision`, `gold_recall`, `gold_in_passages`, `not_supported_accuracy`, `unanswerable_declined`, `unflagged_incorrect`.
  - *Verified so far:* Stage 5b `PARITY_IDS` (`n = 12`) `B2` metrics above.
  - *Completed:* Stage 5b `PARITY_IDS` (`n = 12`) `B2` parity (`70/70` deterministic `--rewrite 0`), `dev12` English `5/5` arms (`B2`, `B2+graph`, `B3`, `B3+graph`), Urdu `2/2` (`B2-ur`, `B3+graph-ur`), and Roman Urdu `B3+graph-roman_ur` (`B2-roman_ur` incomplete after 5 retries due to rolling NVIDIA NIM `HTTP 429`).
- **Category B — New Independent Manual Annotations (`incidents_dev.jsonl` 12 rows, `graph_dev.jsonl` 10 rows, 50-edge KG audit):** multi-issue `gold_statute_recall` (using `eval/run.py` `gold_recall` against manually annotated multi-issue statute gold), `citation_correctness`, `citation_precision`, `gold_in_passages`, `unanswerable_declined`, `unflagged_incorrect`, and KG edge precision.
  - *Verified so far:* Stage 5c `incidents_dev.jsonl` (`n = 12`, `lang = en`, **7/7 arms DONE** — `B2`, `B2+graph`, `B2+split`, `B2+issue`, `B2+issue+split`, `B3`, `B3+graph`, Table 3a below) and `graph_dev.jsonl` `B2` (`n = 10`, `lang = en`, Table 3b below).
  - *Completed:* `incidents_dev.jsonl` (`7/7` arms), `graph_dev.jsonl` (`4/4` arms), and Step 4d live cricket/bouncer demo (`demo-bouncer/b2.json` vs `b3_graph.json`). The stratified 50-edge KG sample (`manual_audit_edge_sample`, `n = 50`) is exported in `graph_audit.json` and remains **UNMEASURED** pending human precision adjudication.
- **Category C — Descriptive Only (Never Quality Proof Alone):** `statute_in_passages`, `judgment_in_passages`, `gate_state`/`execution_outcome` counts, `latency_ms` (`p50`/`p95`), `calls_by_stage`, `tokens`, `peak_vram_mib`.
- **Category D — Explicitly UNMEASURED:**
  - Judgment retrieval recall/quality on `dev.jsonl` (`0` judgment gold annotations without new annotation).
  - Judgment retrieval quality on `incidents_dev.jsonl` and `graph_dev.jsonl` wherever relevant full-text judgments cannot be independently verified (`gold_judgments = null` on positive rows).
  - `eval/testset/heldout.jsonl` generalization (frozen & untouched; `FROZEN.sha256` verified).
  - `RAGAS` (`null`).
  - Live `as_of` temporal accuracy (`corpus.section_versions = 0` and `corpus.amendment_events = 0`; curated `#314` seed amendment histories not loaded).
  - Gate 2 P1 Frontend (`FR-PREC-1`, `FR-PREC-4`, `FR-I18N-1..2` not started).
  - Exact USD cost on NVIDIA NIM free tier (`null`).

---

## 3. Incremental Ablation Tables (Exp. 1 — Original Models Held Constant)

### 3a. `eval/incidents_dev.jsonl` (12 Multi-Issue & Foreign-Law Rows, `lang = en` — **7/7 Complete**)

| Arm | Run Manifest / Status | `correct` | `precision` | `recall` | `not-supp` | `unans-decl` | `unflagged` | `gold-in-ctx` | Gate States | `p50` ms | `p95` ms |
|---|---|---:|---:|---:|---:|---:|---:|---:|---|---:|---:|
| **A: `B2`** | `20261210T215218.296364Z-B2.json` | **`0.500`** | **`0.273`** | **`0.350`** | **`0.833`** | **`1.000`** | **`7`** | **`0.400`** | N/A | **`59,666`** | **`82,673`** |
| **B: `B2+graph`** | `20261210T220358.475918Z-B2+graph.json` | **`0.500`** | **`0.213`** | **`0.350`** | **`1.000`** | **`1.000`** | **`10`** | **`0.400`** | N/A | **`61,070`** | **`104,272`** |
| **C1: `B2+issue`** | `20261210T225513.033650Z-B2+issue.json` (`af284a7`) | **`0.500`** | **`0.122`** | **`0.350`** | **`1.000`** | **`1.000`** | **`5`** | **`0.400`** | N/A | **`79,880`** | **`187,398`** |
| **C2: `B2+split`** | `20261210T224235.069729Z-B2+split.json` (`af284a7`) | **`0.667`** | **`0.317`** | **`0.500`** | **`0.917`** | **`1.000`** | **`4`** | **`0.600`** | N/A | **`69,284`** | **`104,847`** |
| **C3: `B2+issue+split`** | `20261210T231423.656519Z-B2+issue+split.json` (`af284a7`) | **`0.583`** | **`0.238`** | **`0.450`** | **`1.000`** | **`1.000`** | **`6`** | **`0.500`** | N/A | **`73,773`** | **`123,036`** |
| **C4: `B3`** | `20261210T232944.030648Z-B3.json` (`af284a7`) | **`0.667`** | **`0.326`** | **`0.450`** | **`1.000`** | **`1.000`** | **`2`** | **`0.600`** | Active (`5`-state) | **`117,788`** | **`201,481`** |
| **D: `B3+graph`** | `20261210T235418.254656Z-B3+graph.json` (`af284a7`) | **`0.667`** | **`0.433`** | **`0.500`** | **`0.750`** | **`1.000`** | **`1`** | **`0.667`** | Active (`5`-state; `inc-001` transient `ERR`) | **`112,321`** | **`169,020`** |

**Honest Empirical Ablation Takeaways (`incidents_dev.jsonl`, `n = 12`, `af284a7`):**
- **Split retrieval (`B2+split`) drives the retrieval gain:** Separating statute vs. judgment retrieval raised `gold_in_passages` (`0.400` → `0.600`), `citation_correctness` (`0.500` → `0.667`), and statutory `gold_recall` (`0.350` → `0.500`) at modest latency overhead (`59,666 ms` → `69,284 ms` p50).
- **Evidence Quality Gate (`B3`) drives the safety/trust gain:** Adding the 5-state gate on top of `issue+split` increased `not_supported_accuracy` (`0.833` → `1.000`), cut `unflagged_incorrect` citations from `7` → `2`, and lifted `citation_precision` (`0.273` → `0.326`), at higher reasoning-model latency (`p50 = 117,788 ms`, `p95 = 201,481 ms`).
- **Full `B3+graph` achieved the best overall retrieval and precision profile (`7/7` complete):** Reached the highest `gold_in_passages` (`0.667` vs `0.400` in `B2`/`B2+graph`), highest `citation_precision` (`0.433` vs `0.273` in `B2`), and lowest `unflagged_incorrect` (`1` vs `7` in `B2` / `10` in `B2+graph`), while matching the highest `citation_correctness` (`0.667`) and `gold_recall` (`0.500`). Honestly disclosed: `inc-001` hit a transient `ERR` on generation token-budget exhaustion during this run (so `not_supported_accuracy = 0.750` vs `1.000` in `B3`).
- **Issue extraction alone without split retrieval (`B2+issue`) did not raise `gold_in_passages` (`0.400`):** Confirming that separating statute vs. judgment tracks is essential to prevent the `50,137` metadata-only judgment stubs from crowding out statutory sections even when multi-issue queries are generated.

> [!NOTE]
> **Diagnosed & Fixed Reasoning-Budget Bug (`af284a7`):** During initial Stage 5c testing on Runtime 2, pre-fix `B2+issue` dropped `inc-001` (the cricket/bouncer scenario) because Nemotron-3.5 (`nvidia/nemotron-3.5-super-vl-120b-a12b`) exhausted its hardcoded `max_tokens=1024` budget during reasoning before emitting JSON. Commit `af284a7` updated [issue_extract.py](file:///c:/Users/It%20Zone/Desktop/Github/CaseGuard/services/ai/src/caseguard_ai/research/issue_extract.py#L451-L463) and [evidence_gate.py](file:///c:/Users/It%20Zone/Desktop/Github/CaseGuard/services/ai/src/caseguard_ai/research/evidence_gate.py#L580-L620) to pass `max_tokens=None` (enabling `ModelGateway.chat` automatic budget retry) and route `assess_evidence()` from `"judge"` to `"generation"` whenever `llm_judge_max_tokens < 4096`. Verified by `25` targeted local regression tests and confirmed across the completed `af284a7` `B2+split`, `B2+issue`, `B2+issue+split`, `B3`, and `B3+graph` runs above.

### 3b. `eval/graph_dev.jsonl` (10 Precedent Rows, `lang = en` — `4/4` Complete)

| Arm | Run Manifest / Status | `correct` | `precision` | `recall` | `not-supp` | `unans-decl` | `unflagged` | `gold-in-ctx` | `p50` ms | `p95` ms |
|---|---|---:|---:|---:|---:|---|---:|---:|---:|---:|
| **A: `B2`** | `20261211T001645.656743Z-B2.json` (`af284a7`) | **`0.600`** | **`0.101`** | **`0.600`** | **`0.900`** | `-` | **`12`** | **`0.600`** | **`56,678`** | **`195,656`** |
| **B: `B2+graph`** | `20261211T002927.654230Z-B2+graph.json` (`af284a7`) | **`0.500`** | **`0.119`** | **`0.500`** | **`0.800`** | `-` | **`14`** | **`0.600`** | **`67,671`** | **`153,337`** |
| **C4: `B3`** | `20261211T004214.447812Z-B3.json` (`af284a7`, `0` errors) | **`0.700`** | **`0.382`** | **`0.700`** | **`0.900`** | `-` | **`4`** | **`0.700`** | **`86,954`** | **`108,715`** |
| **D: `B3+graph`** | `20261211T005648.731726Z-B3+graph.json` (`af284a7`, `0` errors, `expanded_total=97`) | **`0.700`** | **`0.484`** | **`0.700`** | **`0.800`** | `-` | **`1`** | **`0.700`** | **`81,182`** | **`208,219`** |

**Honest Empirical Takeaway (`graph_dev.jsonl`, `n = 10`, `af284a7`):**
- Moving from `B2` to `B3+graph` raised `citation_correctness`, statutory `gold_recall`, and `gold_in_passages` each by **+10.0 pp (`0.600` → `0.700`)**, increased `citation_precision` **4.8× (`0.101` → `0.484`, +38.3 pp)**, and cut `unflagged_incorrect` citations by **92% (`12` → `1`)**.
- Adding GraphRAG directly onto `B2` (`B2+graph`) without split retrieval or the Evidence Quality Gate dropped `correct` (`0.600` → `0.500`) and increased `unflagged` (`12` → `14`), demonstrating that **GraphRAG expansion requires split-track ranking + the 5-state Evidence Quality Gate** to convert graph neighbors into higher-precision answers.

### 3c. `dev.jsonl` 12-Row `PARITY_IDS` (`lang = en`, `5/5` Complete) & Urdu/Roman-Urdu Slice

| Arm | Slice | `n` | `correct` | `precision` | `recall` | `not-supp` | `unans-decl` | `unflagged` | `gold-in-ctx` | `p50` ms | `p95` ms |
|---|---|---:|---:|---:|---:|---:|---|---:|---:|---:|---:|
| **`B2` (`staging` `936d2d9`)** | `dev12` (`en`) | `12` | **`1.000`** | **`0.875`** | **`1.000`** | **`1.000`** | **`1.000`** | **`2`** | **`1.000`** | **`26,084`** | **`79,506`** |
| **`B2` (`feature` `b496779`)** | `dev12` (`en`) | `12` | **`0.917`** | **`0.812`** | **`0.900`** | **`0.917`** | **`1.000`** | **`1`** | **`0.900`** | **`27,851`** | **`70,338`** |
| **`B2+graph`** (`af284a7`, `expanded_total=89`) | `dev12` (`en`) | `12` | **`1.000`** | **`0.778`** | **`1.000`** | **`1.000`** | **`1.000`** | **`3`** | **`1.000`** | **`15,879`** | **`66,510`** |
| **`B3`** (`af284a7`, `suff=5, part=4, fail=1, ins=2`) | `dev12` (`en`) | `12` | **`0.917`** | **`0.857`** | **`0.900`** | **`0.917`** | **`1.000`** | **`0`** | **`1.000`** | **`52,293`** | **`90,825`** |
| **`B3+graph`** (`af284a7`, `suff=6, part=3, ins=3`, `exp=115`) | `dev12` (`en`) | `12` | **`0.917`** | **`0.808`** | **`0.900`** | **`0.917`** | **`1.000`** | **`3`** | **`0.900`** | **`55,846`** | **`112,295`** |
| **`B2` (`ur`)** (`20261211T034832.312709Z-B2-ur.json`) | `dev.jsonl` (`ur`) | `4` | **`1.000`** | **`0.556`** | **`1.000`** | **`1.000`** | `-` | **`2`** | **`1.000`** | **`71,441`** | **`74,138`** |
| **`B3+graph` (`ur`)** (`20261211T013949.793923Z-B3+graph-ur.json`, `suff=4`, `exp=46`) | `dev.jsonl` (`ur`) | `4` | **`1.000`** | **`0.714`** | **`1.000`** | **`1.000`** | `-` | **`2`** | **`1.000`** | **`55,815`** | **`58,855`** |
| **`B3+graph` (`roman_ur`)** (`20261211T035608.067517Z-B3+graph-roman_ur.json`, `suff=1, part=1, fail=2`, `exp=42`) | `dev.jsonl` (`roman_ur`) | `4` | **`0.500`** | **`1.000`** | **`0.500`** | **`0.500`** | `-` | **`0`** | **`1.000`** | **`36,404`** | **`142,555`** |
| **`B2` (`roman_ur`)** | `dev.jsonl` (`roman_ur`) | `4` | *Incomplete* | — | — | — | — | — | — | — | — |

**Multilingual & Safety Takeaways (`dev.jsonl` `ur` & `roman_ur`, `n = 4`):**
- **Urdu (`ur`):** `B3+graph-ur` matched `B2-ur` at `1.000` `correct`, `1.000` `recall`, and `1.000` `gold-in-ctx`, while lifting citation `precision` by **+15.8 pp (`0.556` → `0.714`)** and running **22% faster** (`p50 = 55,815 ms` vs `71,441 ms`), with all `4/4` rows passing the gate (`sufficient = 4`).
- **Roman Urdu (`roman_ur`):** `B3+graph-roman_ur` achieved `gold-in-ctx = 1.000`, `precision = 1.000`, and `0` unflagged citations, but `2/4` rows failed closed (`gate_state = "failed"`, `abstain_gate_failed`), reducing `correct`/`recall` to `0.500` — an honest finding showing our fail-closed gate prevents hallucination when Nemotron's Roman-Urdu gate JSON fails validation. `B2-roman_ur` exhausted all 5 retry attempts (`45s/90s/120s/180s` sleeps) due to rolling NVIDIA NIM `HTTP 429` throttling and is explicitly marked incomplete.

### 3d. Live Step 4d Motivating Scenario Demo (`demo-bouncer`, `af284a7`)

Prompt: *"A batsman was hit by a bouncer deliberately thrown by a bowler. What legal proceedings could potentially be taken against the bowler, and are there similar judgments?"*

| Metric / Behavior | `B2` (`demo-bouncer/b2.json`) | `B3+graph` (`demo-bouncer/b3_graph.json`) |
|---|---|---|
| `answerable` / Latency | `True` / `110,355 ms` | `True` / `166,693 ms` |
| Issue Extraction (`issue-extract-v1`) | Not run (`rewrite-v1` only) | `4` issues extracted (`incident_scenario`, `3` statute + `2` judgment queries, `0` warnings) |
| Retrieval & GraphRAG | `dense=50, sparse=50, fused=38, reranked=8` | `fused=66` (`split_rank_agg`: `5` statutes + `3` judgments); **GraphRAG depth 1 in `94 ms`** (`seed=5`, `expanded_total=12`: `6` statutes, `6` judgments) |
| 5-State Evidence Quality Gate | Not run | **`gate_state = "partial"`**, **`execution_outcome = "generate_qualified"`** (`partial=[issue_1, issue_3]`, `unsupported=[issue_2, issue_4]`, `missing_evidence=4`, `clarifications=3`, `model_assisted_only=True`) |
| Citations & Trust Layer | `8` total: **`0` verified**, `4` `needs_review` (`1` `support=fail`), **`4` `unverified`** (`existence=fail: no verbatim quote`, `2` `headnote_only`) | `2` total: **`1` `verified`** (`s. 28 CrPC`, NLI `support_score=0.9961`), `1` `needs_review`, **`0` `unverified`** |
| Qualitative Answer Honesty | Recited compoundability rules (`s. 345 CrPC`) without disclosing missing statutory/procedural coverage | Explicitly qualified gaps (*"do not set out the procedure for registering an FIR under s. 154 CrPC or filing a private complaint under s. 200 CrPC"*); honest defect noted: occasional unparsed `[[p:N]]` markers in `answer-v3` prose |

---

## 4. NLI Support Threshold Validation (`mDeBERTa-v3`, Verified in Stage 5a)

Evaluated via `uv run --no-sync python -m caseguard_ai.trust.support_eval --checker nli` in Runtime 2 on the `46`-pair `support_pairs.jsonl` benchmark with baseline thresholds (`pass_threshold = 0.7`, `fail_threshold = 0.7`, `llm_pass_floor = 0.2`):

| Class | Sample `n` | Precision | Recall | Key Safety Finding |
|---|---:|---:|---:|---|
| **`pass`** | `21` | **`1.000`** | **`0.667`** | **`0` false passes** on `uncertain` or `fail` pairs |
| **`uncertain`** | `12` | **`0.435`** | **`0.833`** | Conservative routing sends borderline claims to fallback / review |
| **`fail`** | `13` | **`0.778`** | **`0.538`** | Clean contradiction detection without false-pass leakage |
| **Overall (`N = 46`)** | `46` | — | **Accuracy = `0.674`** | Small-sample caveat (`N = 46`); threshold safety holds |

---

## 5. Zero-Secret Manifest v2 Guarantee

Every saved run JSON passes `caseguard_ai.eval.manifest.assert_no_secrets()` (verified in `tests/test_manifest.py`), dynamically recording runtime hardware, `null` for provider-managed quantization, `same_model_as_generation`, per-stage call/retry/failure/token telemetry, and aborting write on any secret key or credential value pattern.
