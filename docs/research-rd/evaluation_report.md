# CaseGuard AI — Evaluation Report & Reproducible Model Manifests

> **Branch:** `feature/rag-issue-retrieval-gate` · **Frozen Heldout Integrity:** `eval/testset/heldout.jsonl` unread & untouched (`FROZEN.sha256` verified).  
> **Live Measurement Status:** **`PENDING RUNTIME 2 EXECUTION`** — All Tier A offline checks, JS/TS checks, and local Docker Tier B integration tests passed; live B2 parity and controlled Exp. 1 runs execute strictly in isolated Runtime 2 per [runtime2_playbook.md](file:///c:/Users/It%20Zone/Desktop/Github/CaseGuard/docs/research-rd/runtime2_playbook.md).

---

## 1. Mandatory B2 Parity Gate (`staging` @ `936d2d9` vs `feature/rag-issue-retrieval-gate`)

| Check | `staging` B2 | `feature` B2 | Parity Status |
|---|---|---|---|
| `PipelineConfig` defaults & `label` | `hybrid+rerank+rewrite` | `hybrid+rerank+rewrite` | **Verified locally (`test_b3_pipeline.py`)** |
| Deterministic retrieved chunk IDs & ranks (`temp=0.0`) | `PENDING RUNTIME 2` | `PENDING RUNTIME 2` | `PENDING` |
| Citation correctness / precision / recall / abstention | `PENDING RUNTIME 2` | `PENDING RUNTIME 2` | `PENDING` |

---

## 2. Strict 4-Category Metric Reporting Framework

- **Category A — Existing Gold Annotations (`eval/testset/dev.jsonl`, 78 rows, statute-only gold):** `citation_correctness`, `citation_precision`, `gold_recall`, `gold_in_passages`, `not_supported_accuracy`, `unanswerable_declined`, `unflagged_incorrect`.
- **Category B — New Independent Manual Annotations (`incidents_dev.jsonl`, `graph_dev.jsonl`, `judgment_calib.jsonl`, 50-edge KG audit):** multi-issue `gold_statute_recall`, `gold_judgment_recall` *(strictly where judgments are independently verified)*, `legal_issue_coverage`, `expected_missing_evidence`, KG edge precision. Annotator count & Cohen's κ (or `single_annotator_preliminary` label) recorded explicitly.
- **Category C — Descriptive Only (Never Quality Proof Alone):** `statute_in_passages`, `judgment_in_passages`, `gate_state`/`execution_outcome` counts, `latency_ms` (mean/p50/p95), `calls_by_stage`, `tokens`, `peak_vram_mib`.
- **Category D — Explicitly Unmeasured:**
  - Judgment retrieval quality on `dev.jsonl` (`0` judgment gold annotations).
  - Judgment retrieval quality on `incidents_dev.jsonl` wherever relevant full-text judgments cannot be independently verified.
  - `eval/testset/heldout.jsonl` generalization (frozen & untouched).
  - `RAGAS` (`null`).
  - Live `as_of` temporal accuracy (`0` curated production amendment rows `#314`).
  - Exact USD cost on NVIDIA NIM free tier (`null`).

---

## 3. Incremental Ablation Table (Exp. 1 — Original Models Held Constant)

| Arm | `dev.jsonl` Correct | `dev.jsonl` Gold-in-Ctx | `incidents_dev` Statute Recall | `incidents_dev` Gate States | p50 Latency |
|---|---|---|---|---|---|
| **A: `B2`** | `PENDING` | `PENDING` | `PENDING` | N/A | `PENDING` |
| **B: `B2+graph`** | `PENDING` | `PENDING` | `PENDING` | N/A | `PENDING` |
| **C1: `B2+issue`** | `PENDING` | `PENDING` | `PENDING` | N/A | `PENDING` |
| **C2: `B2+split`** | `PENDING` | `PENDING` | `PENDING` | N/A | `PENDING` |
| **C3: `B2+issue+split`** | `PENDING` | `PENDING` | `PENDING` | N/A | `PENDING` |
| **C4: `B3`** | `PENDING` | `PENDING` | `PENDING` | `PENDING` | `PENDING` |
| **D: `B3+graph`** | `PENDING` | `PENDING` | `PENDING` | `PENDING` | `PENDING` |

---

## 4. NLI Support Threshold Validation (`mDeBERTa-v3`)
- Baseline thresholds (`pass_threshold=0.7`, `fail_threshold=0.7`, `llm_pass_floor=0.2`): evaluated via `uv run --no-sync python -m caseguard_ai.trust.support_eval --checker nli` on 46-pair `support_pairs.jsonl` in Runtime 2 (`PENDING RUNTIME 2 EXECUTION`; small-sample caveat documented).

---

## 5. Zero-Secret Manifest v2 Guarantee
Every saved run JSON passes `caseguard_ai.eval.manifest.assert_no_secrets()` (verified in `tests/test_manifest.py`), dynamically recording runtime hardware, `null` for provider-managed quantization, `same_model_as_generation`, per-stage call/retry/failure/token telemetry, and aborting write on any secret key or credential value pattern.
