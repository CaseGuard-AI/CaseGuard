# CaseGuard AI — Dataset Quality & Retrieval Readiness Report

> **Branch:** `feature/rag-issue-retrieval-gate` · **Audit Script:** [corpus_audit.py](file:///c:/Users/It%20Zone/Desktop/Github/CaseGuard/services/ai/src/caseguard_ai/eval/corpus_audit.py)  
> **Live Measurement Status:** **`PENDING RUNTIME 2 EXECUTION`** (Runtime 1 kept 100% untouched; live PostgreSQL counts will be populated directly from `corpus_audit.json` generated in isolated Runtime 2 against verified `eval-frozen-2`).

---

## 1. Verified Schema & Document Classification Rules (Code-Verified)

- **Tables (`services/ai/src/caseguard_ai/db/tables.py`):** `corpus.documents`, `corpus.document_sections`, `corpus.chunks` (`embedding Vector(1024)`, `tsv tsvector`, `ordinal`, `section_id`, `locator`, `headnote_only`, `third_party`, `chunker_version`), `corpus.corpus_meta`, `corpus.amendment_events`, `corpus.graph_entities`, `corpus.graph_edges`.
- **Verified Legislation Kinds (`load.py:126-140`, `multi_query.py`):** `STATUTE_KINDS = ("statute", "rule")`. `'other'` is **never** assumed to be a statute; `corpus_audit.py` inspects every `(kind, source_key)` pair and lists every non-judgment document title.
- **3-Tier Judgment Classification Reconciliation (`shc_caselaw.py:361-375`, `classify.py:442-447`):**
  1. **Full-text judgments:** `headnote_only = false`.
  2. **Headnote-only WITH actual headnote text:** `headnote_only = true AND (NULLIF(BTRIM(summary),'') IS NOT NULL OR NULLIF(BTRIM(raw->>'head_note'),'') IS NOT NULL)`.
  3. **Metadata-only stubs (flagged `headnote_only = true`, NO headnote text):** `headnote_only = true` with both `summary` and `raw->>'head_note'` empty.

---

## 2. Corpus Statistics & Quality Findings (Populated From Runtime 2 `corpus_audit.json`)

| Metric | Denominator | Method | Historical Reference (Unverified Live) | Live Verified Value (`eval-frozen-2`, Runtime 2) |
|---|---|---|---|---|
| Total documents | Full corpus | Full SQL scan | `56,658` (`eval/runs/...`) | `PENDING RUNTIME 2 EXECUTION` |
| Total chunks | Full corpus | Full SQL scan | `60,769` (chunker v2) | `PENDING RUNTIME 2 EXECUTION` |
| Legislation docs (`statute`/`rule`) | Full corpus | Full SQL scan | ~`9` | `PENDING RUNTIME 2 EXECUTION` |
| Judgment Tier 1: Full-text | All judgments | Full SQL scan | ~`475` (`work-log.md:95`) | `PENDING RUNTIME 2 EXECUTION` |
| Judgment Tier 2: Headnote w/ text | All judgments | Full SQL scan | Combined w/ Tier 1 ~`6,512` (11.5%) | `PENDING RUNTIME 2 EXECUTION` |
| Judgment Tier 3: Metadata-only stubs | All judgments | Full SQL scan | `50,137 / 56,649` (`88.5%`) | `PENDING RUNTIME 2 EXECUTION` |
| `corpus.amendment_events` rows | Full table | Full SQL scan | `0` curated prod rows (`#314`) | `PENDING RUNTIME 2 EXECUTION` |
| Stratified OCR / encoding scan | `n <= 200 / 150 / 150` per stratum | Stratified sample (95% Wilson CI, **never extrapolated**) | — | `PENDING RUNTIME 2 EXECUTION` |

---

## 3. Prioritized Corpus Recommendations (Impact vs. Cost)

1. **[P0 — Zero Re-embed Cost] Separate Statute/Rule vs. Judgment Tracks & Penalize Headnote Stubs:** Implemented in `retrieval/multi_query.py` (`STATUTE_KINDS = ("statute", "rule")`, `JUDGMENT_KINDS = ("judgment",)`).
2. **[P1 — Human Curation Cost] Curate Seed Statute Amendment Histories (`#314`):** Required to unlock live `FR-GRAPH-2` and `FR-TEMP-5` `as_of` accuracy on the 8 seed statutes.
3. **[P2 — High Crawl + Re-embed Cost, Deferred] Full-Text PDF Judgment Crawl & Chunker v3 Re-embedding:** Replaces metadata-only stubs (~88.5% historical) with full judgment text; requires dedicated re-embedding run and new frozen corpus dump (`eval-frozen-3`).
