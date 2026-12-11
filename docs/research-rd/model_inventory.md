# CaseGuard AI — Complete Model Inventory & Hardware/Compute Analysis

> **Branch:** `feature/rag-issue-retrieval-gate` · **Base Commit:** `staging` @ `936d2d9bf4d090baf64be9ab7c1b4c550ff81e84`  
> **Rule:** Every model identifier, revision, device wiring, and licence below is verified directly from source code (`config.py`, `api/deps.py`, `uv.lock`, Hugging Face model cards). Any unverified runtime measurement is explicitly marked **`UNVERIFIED (pending Runtime 2 discovery)`**.

---

## 1. Active Production & Evaluation Model Inventory (Original Baseline Held Constant in Exp. 1)

| # | Role | Exact Model Identifier | Pinned Revision | Provider / Backend | Context / Max Len | Precision / Quantization | Configured In | Used In | Known Limitations |
|---|---|---|---|---|---|---|---|---|---|
| 1 | **Embedding** | `BAAI/bge-m3` | `5617a9f61b028005a4858fdac845db406aefb181` | Hugging Face local (`sentence-transformers==6.3.0`) | 1024-d dense, `max_seq_length=1024` | Local FP32 (`enabled: false`) | `config.py:EmbeddingSettings`, `api/deps.py:42` | Prod + Eval | Weak on Roman Urdu directly (#292), mitigated by `translate-v2`. |
| 2 | **Cross-Encoder Reranker** | `BAAI/bge-reranker-v2-m3` | `953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e` | Hugging Face local (`CrossEncoder`) | `max_length=1024`, raw logit output | Local FP32 (`enabled: false`) | `config.py:EmbeddingSettings`, `api/deps.py:50` | Prod + Eval | Raw logits are query-dependent; cross-query `max()` mixing is invalid (fixed via per-query RRF rank aggregation in B3). |
| 3 | **NLI Citation Support** | `MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7` | `b5113eb38ab63efdd7f280f8c144ea8b13f978ce` | Hugging Face local (`AutoModelForSequenceClassification`) | `max_length=512` | Local FP32 (`enabled: false`) | `config.py:EmbeddingSettings`, `api/deps.py:62`, `trust/support.py` | Prod + Eval | `pass_threshold=0.7`, `fail_threshold=0.7`, `llm_pass_floor=0.2` are TBD-13 defaults; validated via `support_eval.py` (46 pairs — small-sample caveat). |
| 4 | **Generation LLM** | `nvidia/nemotron-3.5-super-vl-120b-a12b` | `"unknown"` (provider-managed) | NVIDIA NIM (`openai-compat-httpx`, `https://integrate.api.nvidia.com/v1`) | `max_tokens=4096` (retries up to 16,384) | `enabled: null`, `precision: "provider-managed"` | `.env` (`LLM_GENERATION_*`), `gateway/client.py` | Prod + Eval | Same model as `LLM_JUDGE_MODEL` (self-judging bias); free-tier latency & rate limits. |
| 5 | **Query Translation** | Same as Generation (`translate-v2`) | `"unknown"` | NVIDIA NIM (`generation` role) | Short query | `enabled: null`, `precision: "provider-managed"` | `research/answer.py:308` | Prod + Eval (UR / Roman UR) | Adds 1 LLM call on non-English queries. |
| 6 | **Query Rewrite (B2)** | Same as Generation (`rewrite-v1`) | `"unknown"` | NVIDIA NIM (`generation` role) | ≤25 words | `enabled: null`, `precision: "provider-managed"` | `research/answer.py:323` | B2 / B2+graph / C2 | Compresses multi-issue incidents into 1 short line; **replaced by `issue-extract-v1` in B3**. |
| 7 | **Issue Extraction (B3)** | Same as Generation (`issue-extract-v1`) | `"unknown"` | NVIDIA NIM (`generation` role) | `max_tokens=None` (`4096`, retries up to `16,384` after `af284a7`), `temp=0.0` | `enabled: null`, `precision: "provider-managed"` | `research/issue_extract.py` | B3 / C1 / C3 / D | Caps active issues at 4; signals overflow via `issues_truncated` + `omitted_issue_summaries` (never silent). |
| 8 | **Evidence Quality Gate (B3)** | Same as Judge/Generation (`evidence-gate-v1`) | `"unknown"` | NVIDIA NIM (`judge` role if `llm_judge_max_tokens >= 4096`, else `generation` after `af284a7`) | `max_tokens=None` (`4096`, retries up to `16,384` after `af284a7`), `temp=0.0` | `enabled: null`, `precision: "provider-managed"` | `research/evidence_gate.py` | B3 / D | **Model-assisted assessment ONLY — NOT independent legal validation.** Default fail-closed on malformed JSON / error. |
| 9 | **Citation Support Judge** | `nvidia/nemotron-3.5-super-vl-120b-a12b` (`support-v1`) | `"unknown"` | NVIDIA NIM (`judge` role) | `max_tokens=1024`, `llm_pass_floor=0.2` | `enabled: null`, `precision: "provider-managed"` | `.env` (`LLM_JUDGE_*`), `trust/support.py` | Prod + Eval (NLI uncertain fallback only) | **CRITICAL LIMITATION: `same_model_as_generation = true`.** Self-judging bias disclosed in every manifest v2 run. |

---

## 2. Optional P2 Candidate Model Comparison Matrix (Isolated Runtime 2 Only — Strictly After P0)

| Candidate Model | Role | Licence | Inference Backend | Est. VRAM (Prelim.) | Benefits | Limitations & Deployment Constraints | Evaluation Methodology |
|---|---|---|---|---|---|---|---|
| `Qwen/Qwen3-Reranker-0.6B` | Reranker (Exp. 2) | **Apache-2.0** | `AutoModelForCausalLM` (`"yes"`/`"no"` logits — NOT `CrossEncoder`) | ~1.5–2.5 GiB (bf16/fp16) | 32K context, multilingual, modern causal reranker | Requires custom causal-LM wrapper & **separate score calibration** (never reuse BGE thresholds) | Exp. 2 vs `BGE-Reranker-v2-M3` on `dev.jsonl` + `incidents_dev.jsonl` + separate `judgment_calib.jsonl` calibration |
| `Qwen/Qwen3-Reranker-4B` | Reranker (Exp. 2, hardware-gated) | **Apache-2.0** | `AutoModelForCausalLM` (`"yes"`/`"no"` logits) | ~8–10 GiB (bf16) | Higher capacity than 0.6B | Higher latency/VRAM; requires L4/A100 discovered in Stage 0.5 | Same as above, only if Runtime 2 VRAM allows |
| `jinaai/jina-reranker-v2-base-multilingual` | Reranker (reference only) | **CC-BY-NC-4.0 (Non-Commercial)** | `AutoModelForSequenceClassification` | ~1.2 GiB | Fast multilingual reranker | **BLOCKED from commercial/production self-hosting** by CC-BY-NC-4.0 | Lowest-priority benchmark-only reference; never recommended for deployment |
| `Qwen/Qwen3-8B` | Independent Secondary Evaluator (Exp. 3) | **Apache-2.0** | Local `transformers` (bf16 or NF4 `bitsandbytes`, full config recorded) | ~16 GiB (bf16) or ~6–7 GiB (4-bit NF4) | Reduces shared-model self-judging bias vs Nemotron | **Does NOT eliminate evaluator bias & is NOT legal ground truth** | Exp. 3 vs Nemotron judge + manual adjudication of `N=20–30` disagreements |
| `Qwen/Qwen3-Embedding-0.6B` | Embedding (Exp. 4, isolated sample only) | **Apache-2.0** | `sentence-transformers` / `transformers` (1024-d MRL) | ~1.5–2.5 GiB | 32K context, MRL 32–1024 dims | Production re-embedding of 60,769 chunks NOT authorized here | Exp. 4 strictly on **isolated read-only sample** (labelled `isolated_sample_only`) + re-embed cost model |

---

## 3. Hardware, Device Wiring & TPU Analysis

- **Verified Device Wiring (`api/deps.py:42,50,62`):** `BgeM3Embedder`, `BgeReranker`, and `NliSupportChecker` each independently accept `device = s.embedding_device or default_device()` (`"cuda"` if available else `"cpu"`).
- **Locked PyTorch/Transformers Stack (`uv.lock`):** `torch==2.15.0`, `transformers==5.22.2` (native `qwen3` support, `>=4.51.0`), `sentence-transformers==6.3.0`.
- **TPU Assessment:** Colab TPU is **not recommended** for CaseGuard's current inference/eval workloads because `sentence-transformers`, `CrossEncoder`, and `bitsandbytes` depend on CUDA/PyTorch (`torch_xla` rewrite offers no benefit for 78-row evaluation workloads and adds high compatibility risk). **Use NVIDIA GPU on isolated Runtime 2 (T4 / L4 / A100 as discovered in Stage 0.5).**
- **Live Runtime 2 Hardware Discovery (Verified in Stage 0.5):**
  - **Account / Plan:** Google Colab Pro (`caseguard205@gmail.com`), `200.0` CU initial balance (`197.84` CU remaining after Stage 5a + Stage 5b; ~`2.73` CU/hr burn rate on L4).
  - **Available Accelerators:** `CPU`, `G4 GPU`, `A100 GPU`, `L4 GPU`, `T4 GPU`, `v6e-1 TPU`, `v5e-1 TPU` (`H100 GPU` gated behind Ultra).
  - **Selected Runtime 2 GPU:** **`NVIDIA L4` (`23,034 MiB` total VRAM, `22,564 MiB` free at idle, driver `580.82.07`)**, `52.96 GiB` System RAM, `235.58 GiB` free disk, Python `3.13.18` (Colab host) / `3.12` (`uv` venv), `torch==2.15.0+cu132`, active device **`cuda`**.
  - **Live `mDeBERTa-v3` NLI Baseline (`support_eval --checker nli`, `N = 46` pairs, `pass >= 0.7`, `fail >= 0.7`):** `accuracy = 0.674` (`31/46`); `pass` precision **`1.000`** (`0` false passes on `uncertain`/`fail`), recall `0.667` (`14/21`); `uncertain` precision `0.435`, recall `0.833` (`10/12`); `fail` precision `0.778`, recall `0.538` (`7/13`). *(No false-pass safety failure detected on contradictions, so Exp. 5 NLI replacement is not triggered.)*
