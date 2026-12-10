# CaseGuard AI — Dataset Quality & Retrieval Readiness Report (Live Runtime 2 Verified)

> **Branch:** `feature/rag-issue-retrieval-gate` (`b496779`) · **Corpus Snapshot:** `eval-frozen-2` (`2026-11-28-4`, SHA-256 `1369afea326d4665...`)  
> **Audit Environment:** Isolated Colab Runtime 2 (`NVIDIA L4`, 23,034 MiB VRAM, 52.96 GiB RAM, PostgreSQL 17 + pgvector; `0` private rows in `ai.case_chunks`; Runtime 1 completely untouched).  
> **Audit Script:** [corpus_audit.py](file:///c:/Users/It%20Zone/Desktop/Github/CaseGuard/services/ai/src/caseguard_ai/eval/corpus_audit.py) (100% read-only SQL).

---

## 1. Verified Schema & Full-Corpus Table Counts (`100%` SQL Scan)

| Table | Live Verified Rows (`eval-frozen-2`) | Notes |
|---|---:|---|
| `corpus.documents` | **`56,658`** | `9` statutes + `56,649` judgments (`0` `'rule'`, `0` `'other'`) |
| `corpus.chunks` | **`60,769`** | Chunker v2; `0` missing embeddings; `0` empty chunks |
| `corpus.graph_entities` | **`66,507`** | Rebuilt with repaired `graph.build` (`statute`, `section`, `judgment`, `court`) |
| `corpus.graph_edges` | **`12,724`** | `0` duplicates, `0` missing provenance |
| `corpus.amendment_events` | **`0`** | Curated production seed histories (`#314`) remain human-blocked / incomplete |
| `corpus.section_versions` | **`0`** | Populated only once curated amendment histories (`#314`) are loaded |

---

## 2. Verified Legislation Documents (100% Full Enumeration — Zero `'other'` Assumption)

All **9** non-judgment documents in `eval-frozen-2` are verified `kind = 'statute'`, `source_key = 'pakistan_code'`, `language = 'en'`:

| # | Statute Title | Kind | Chars |
|---|---|---|---:|
| 1 | Code of Civil Procedure (CPC), 1908 (Under Review) | `statute` | `803,319` |
| 2 | Code of Criminal Procedure (CrPC), 1898 (Under Review) | `statute` | `795,319` |
| 3 | Pakistan Penal Code (PPC), 1860 (Under Review) | `statute` | `507,973` |
| 4 | Contract Act, 1872 | `statute` | `167,695` |
| 5 | Qanun-e-Shahadat Order, 1984 (QSO) | `statute` | `155,700` |
| 6 | Limitation Act, 1908 | `statute` | `89,277` |
| 7 | Specific Relief Act, 1877 | `statute` | `83,910` |
| 8 | Fiscal Responsibility and Debt Limitation Act, 2005 | `statute` | `29,354` |
| 9 | Professions Tax Limitation Act, 1941 | `statute` | `2,974` |

**Verified Finding:** `STATUTE_KINDS = ("statute", "rule")` captures 100% of real legislation documents without ever assuming `'other'` is statutory.

---

## 3. Exact 3-Tier Judgment Reconciliation (`N = 56,649`, Full SQL Scan)

| Judgment Tier | Exact SQL Definition | Count | Share of `56,649` | Retrieval Usefulness |
|---|---|---:|---:|---|
| **Tier 1: Full-Text Judgments** | `NOT headnote_only` | **`462`** | **`0.82%`** | Substantive precedent reasoning; primary source for fact-to-law precedent retrieval |
| **Tier 2: Headnote-Only WITH Headnote Text** | `headnote_only AND (summary/raw->>'head_note' non-empty)` | **`6,050`** | **`10.68%`** | Summary legal points only; flagged `headnote_only` in Trust Layer |
| **Tier 3: Metadata-Only Stubs (No Headnote Text)** | `headnote_only AND summary & head_note empty` | **`50,137`** | **`88.50%`** | Title/metadata stubs only; penalized/filtered so they do not crowd out statutes or full-text cases |

*Reconciliation note:* The `88.50%` figure (`50,137 / 56,649`) is strictly **Tier 3 (metadata-only stubs)**; the remaining `11.50%` (`6,512` records) decomposes cleanly into **`462` full-text judgments (`0.82%`)** + **`6,050` headnote-with-text records (`10.68%`)**.

---

## 4. Full-Corpus Completeness, Chunk Lengths & Stratified Sample Quality

### Full-Corpus Completeness (`N = 56,658` docs / `60,769` chunks)
- Missing `title`: **`0 / 56,658`** (`0.0%`)
- Missing `court` (judgments): **`0 / 56,649`** (`0.0%`)
- Missing `decided_on` (judgments): **`0 / 56,649`** (`0.0%`)
- Missing `official_url`: **`0 / 56,658`** (`0.0%`)
- Missing `full_text`: **`0 / 56,658`** (`0.0%`)
- Duplicate `content_hash`: **`0 / 56,658`** (`0.0%`)
- Missing reporter `citation` (judgments): **`47,161 / 56,649`** (`83.25%` — mostly unreported SHC orders/stubs)
- Empty chunks (`0` chars): **`0 / 60,769`** · Near-empty chunks (`< 20` chars): **`11 / 60,769`** (`0.018%`) · Missing embeddings: **`0 / 60,769`**
- Chunk character lengths: `min = 14`, `median = 154.0`, `mean = 264.1`, `p95 = 1,077.6`, `max = 3,136` chars.

### Stratified Sample Encoding & Short-Chunk Scan (`seed = 42`, **NEVER Extrapolated to Full Corpus**)
| Stratum | Sample `n` | UTF-8 Replacement Char (`\ufffd`) | 95% Wilson CI | Short `< 50` Chars | 95% Wilson CI |
|---|---:|---:|---|---:|---|
| Full-text judgments | `200` | `0` (`0.0%`) | `[0.0000, 0.0188]` | `1` (`0.5%`) | `[0.0009, 0.0278]` |
| Headnote with text | `150` | `0` (`0.0%`) | `[0.0000, 0.0250]` | `0` (`0.0%`) | `[0.0000, 0.0250]` |
| Metadata-only stubs | `150` | `0` (`0.0%`) | `[0.0000, 0.0250]` | `0` (`0.0%`) | `[0.0000, 0.0250]` |

---

## 5. Prioritized Corpus Recommendations (Impact vs. Implementation Cost)
1. **[P0 — Implemented, Zero Re-Embed Cost]** Separate `STATUTE_KINDS = ("statute", "rule")` vs `JUDGMENT_KINDS = ("judgment",)` with headnote-stub penalization and zero forced quotas (`retrieval/multi_query.py`).
2. **[P1 — Human Legal Curation Cost]** Populate `corpus.amendment_events` & `corpus.section_versions` for the 8–9 seed statutes (`#314`) to enable live `FR-GRAPH-2` and `FR-TEMP-5` `as_of` accuracy.
3. **[P2 — High Crawl + Re-Embed Cost, Deferred]** Expand full-text PDF judgment ingestion (currently only `462` / `0.82%` of judgments, all from SHC) and add Supreme Court + High Court full-text judgments under Chunker v3 (`eval-frozen-3`).
