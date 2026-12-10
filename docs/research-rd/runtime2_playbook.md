# Isolated Colab Runtime 2 Playbook — Hardware Discovery, Audits, B2 Parity & Ablations

> **CRITICAL SAFETY RULE:** **NEVER run any cell below on Colab Runtime 1.** Runtime 1 (active FastAPI `:8000`, PostgreSQL, and `cloudflared` tunnel) must remain **100% untouched**. Open a **brand-new Colab notebook (Runtime 2)** with Google AI Pro GPU attached. If Runtime 2 cannot allocate a GPU or restore `eval-frozen-2`, **STOP and report** — never fall back to Runtime 1.

---

## Cell 1 — Stage 0.5 Hardware Discovery & Compute Check (Run First)

```python
import os, platform, shutil, subprocess, torch, transformers, sentence_transformers

print("Python:", platform.python_version(), "| Platform:", platform.platform())
print("torch:", torch.__version__, "| transformers:", transformers.__version__, "| sentence-transformers:", sentence_transformers.__version__)
print("CUDA available:", torch.cuda.is_available(), "| CUDA:", torch.version.cuda)
if torch.cuda.is_available():
    p = torch.cuda.get_device_properties(0)
    print(f"GPU: {p.name} | VRAM: {p.total_memory / (1024**2):.1f} MiB | CC: {p.major}.{p.minor}")
    !nvidia-smi --query-gpu=name,memory.total,memory.free,driver_version --format=csv
else:
    print("WARNING: No GPU detected — check Colab accelerator before running models.")
print("Disk free (GiB):", round(shutil.disk_usage("/content").free / (1024**3), 2))
```

---

## Cell 2 — Clean Isolated Checkouts (`staging` Parity + `feature` Branch)

Inspect `/content` first — **never `rm -rf` blindly**. Clone untouched `staging` (`936d2d9bf4d090baf64be9ab7c1b4c550ff81e84`) into `/content/cg-staging` (for mandatory B2 parity) and `feature/rag-issue-retrieval-gate` into `/content/cg-feature`.

```python
import os, subprocess

for d in ("/content/cg-staging", "/content/cg-feature"):
    if os.path.exists(d):
        raise RuntimeError(f"Directory {d} already exists — inspect it manually before continuing.")

!git clone --branch staging --single-branch https://github.com/CaseGuard-AI/CaseGuard.git /content/cg-staging
!git -C /content/cg-staging checkout 936d2d9bf4d090baf64be9ab7c1b4c550ff81e84
!git clone --branch feature/rag-issue-retrieval-gate --single-branch https://github.com/CaseGuard-AI/CaseGuard.git /content/cg-feature

!git -C /content/cg-staging rev-parse HEAD
!git -C /content/cg-feature rev-parse HEAD
!sha256sum /content/cg-feature/eval/testset/heldout.jsonl && cat /content/cg-feature/eval/testset/FROZEN.sha256
```

---

## Cell 3 — Ephemeral Isolated PostgreSQL 17 + pgvector + Verified `eval-frozen-2` Restore

**Zero `.env` copying.** Uses Colab Secrets (`NVIDIA_API_KEY`, `HF_TOKEN`) + fresh ephemeral Runtime 2 database passwords (`chmod 0600`, never printed) + explicit non-secret config allowlist.

```python
import os, secrets, subprocess
from google.colab import userdata

# Ephemeral Runtime 2 Postgres passwords (never logged or exported)
app_pw = secrets.token_urlsafe(24)
ai_pw = secrets.token_urlsafe(24)
pg_pw = secrets.token_urlsafe(24)

# Install PostgreSQL 17 + pgvector in Runtime 2
!apt-get -qq update && apt-get -qq install -y postgresql-17 postgresql-17-pgvector uv
!service postgresql start

# Create ephemeral database & bootstrap roles/schemas
subprocess.run(["sudo", "-u", "postgres", "psql", "-c", f"ALTER USER postgres PASSWORD '{pg_pw}';"], check=True)
subprocess.run(["sudo", "-u", "postgres", "createdb", "caseguard_r2"], check=True)
subprocess.run([
    "sudo", "-u", "postgres", "psql", "-d", "caseguard_r2", "-X", "-q", "-v", "ON_ERROR_STOP=1",
    "-v", f"app_pw={app_pw}", "-v", f"ai_pw={ai_pw}",
    "-f", "/content/cg-feature/infra/db/sql/bootstrap.sql",
], check=True)

# Explicit non-secret allowlist + Colab Secrets ONLY (never copy .env)
os.environ["POSTGRES_HOST"] = "127.0.0.1"
os.environ["POSTGRES_PORT"] = "5432"
os.environ["POSTGRES_DB"] = "caseguard_r2"
os.environ["AI_DATABASE_URL"] = f"postgresql+psycopg://caseguard_ai:{ai_pw}@127.0.0.1:5432/caseguard_r2"
os.environ["EMBEDDING_MODEL"] = "BAAI/bge-m3"
os.environ["EMBEDDING_REVISION"] = "5617a9f61b028005a4858fdac845db406aefb181"
os.environ["RERANKER_MODEL"] = "BAAI/bge-reranker-v2-m3"
os.environ["RERANKER_REVISION"] = "953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e"
os.environ["SUPPORT_MODEL"] = "MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7"
os.environ["SUPPORT_REVISION"] = "b5113eb38ab63efdd7f280f8c144ea8b13f978ce"
os.environ["LLM_GENERATION_PROVIDER"] = "nvidia-nim"
os.environ["LLM_GENERATION_MODEL"] = "nvidia/nemotron-3.5-super-vl-120b-a12b"
os.environ["LLM_GENERATION_BASE_URL"] = "https://integrate.api.nvidia.com/v1"
os.environ["LLM_GENERATION_API_KEY"] = userdata.get("NVIDIA_API_KEY")
os.environ["LLM_JUDGE_PROVIDER"] = "nvidia-nim"
os.environ["LLM_JUDGE_MODEL"] = "nvidia/nemotron-3.5-super-vl-120b-a12b"
os.environ["LLM_JUDGE_BASE_URL"] = "https://integrate.api.nvidia.com/v1"
os.environ["LLM_JUDGE_API_KEY"] = userdata.get("NVIDIA_API_KEY")
os.environ["HF_TOKEN"] = userdata.get("HF_TOKEN")
os.environ["HF_CORPUS_REPO"] = "caseguard/corpus"

print("Runtime 2 environment configured via explicit allowlist (zero .env copied).")
```

Install dependencies & pull + SHA-256 verify `eval-frozen-2`, then run migrations and rebuild KG on the Runtime 2 DB:

```bash
cd /content/cg-feature/services/ai && uv sync --frozen
cd /content/cg-staging/services/ai && uv sync --frozen
cd /content/cg-feature/services/ai && uv run --no-sync alembic upgrade head
```

Download `eval-frozen-2` (`dumps/2026-11-28-4/corpus.dump` & `manifest.json`) from `caseguard/corpus`, verify SHA-256 against `manifest.json`, `pg_restore` into `caseguard_r2`, assert zero private rows (`SELECT count(*) FROM ai.case_chunks` == 0), then run `uv run --no-sync python -m caseguard_ai.graph.build`.

---

## Cell 4 — Stage 5a Read-Only Corpus Audit, KG Audit & NLI Validation

```bash
mkdir -p /content/r2-results
cd /content/cg-feature/services/ai

# 1. Full-corpus + stratified read-only corpus audit
uv run --no-sync python -m caseguard_ai.eval.corpus_audit --out /content/r2-results/corpus_audit.json

# 2. Read-only KG audit + 50-edge manual audit sample (BEFORE & AFTER graph.build)
uv run --no-sync python -m caseguard_ai.eval.graph_audit --out /content/r2-results/graph_audit_after.json --sample-edges 50

# 3. mDeBERTa-v3 NLI threshold evaluation on 46-pair support_pairs.jsonl
uv run --no-sync python -m caseguard_ai.trust.support_eval --checker nli | tee /content/r2-results/nli_support_eval.txt
```

---

## Cell 5 — Stage 5b Mandatory B2 Parity (`staging` vs `feature`)

Runs identical B2 config (`temp=0.0`, same Runtime 2 DB, same `nvidia-nim` provider) from untouched `staging` (`936d2d9...`) and from `feature/rag-issue-retrieval-gate`:

```bash
mkdir -p /content/r2-results/parity-staging /content/r2-results/parity-feature

# Staging B2
cd /content/cg-staging/services/ai
uv run --no-sync python -m caseguard_ai.eval.run --baseline B2 --providers nvidia-nim --out /content/r2-results/parity-staging

# Feature B2
cd /content/cg-feature/services/ai
uv run --no-sync python -m caseguard_ai.eval.run --baseline B2 --providers nvidia-nim --out /content/r2-results/parity-feature

# Compare parity
uv run --no-sync python -m caseguard_ai.eval.run compare /content/r2-results/parity-staging/*-B2.json /content/r2-results/parity-feature/*-B2.json
```

---

## Cell 6 — Stage 5c Controlled Exp. 1, Incremental Ablations & GraphRAG A/B/C/D

```bash
mkdir -p /content/r2-results/exp1-dev /content/r2-results/exp1-incidents /content/r2-results/exp1-graph
cd /content/cg-feature/services/ai

# Primary end-to-end arms on dev.jsonl (78 rows)
for base in B2+graph B3 B3+graph; do
  uv run --no-sync python -m caseguard_ai.eval.run --baseline "$base" --providers nvidia-nim --out /content/r2-results/exp1-dev
done

# Incremental ablations (C1, C2, C3) on incidents_dev.jsonl (12 rows) & graph_dev.jsonl (10 rows)
for base in B2 B2+graph B2+issue B2+split B2+issue+split B3 B3+graph; do
  uv run --no-sync python -m caseguard_ai.eval.run --baseline "$base" --dataset ../../eval/incidents_dev.jsonl --providers nvidia-nim --out /content/r2-results/exp1-incidents
done

for base in B2 B2+graph B3 B3+graph; do
  uv run --no-sync python -m caseguard_ai.eval.run --baseline "$base" --dataset ../../eval/graph_dev.jsonl --providers nvidia-nim --out /content/r2-results/exp1-graph
done

# Urdu & Roman Urdu regression subset on B3+graph
uv run --no-sync python -m caseguard_ai.eval.run --baseline B3+graph --language ur --providers nvidia-nim --out /content/r2-results/exp1-dev
uv run --no-sync python -m caseguard_ai.eval.run --baseline B3+graph --language roman_ur --providers nvidia-nim --out /content/r2-results/exp1-dev

# Package all zero-secret JSON results for download
cd /content && zip -qr r2-results.zip r2-results
```
