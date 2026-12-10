"""Hybrid retrieval (#19, PRD §8.2, FR-RES-2, FR-RES-4, FR-CASE-6).

    dense top 50  (pgvector cosine)  ─┐
                                      ├─ RRF (k = 60) → top 20 ─┐
    sparse top 50 (Postgres FTS)     ─┘                         ├─ cross-encoder → top 8
                  └─ sparse top 20 not already there (#308) ─────┘

- **Scope is applied inside SQL**, in both searches (FR-CASE-6): the public corpus, plus the
  caller's own case chunks (``ai.case_chunks``) only where ``user_id`` is the caller's *and*
  ``case_id`` is in ``allowedCaseIds``. An empty list means the public corpus only. Nothing
  is filtered afterwards in Python, so a bug further on cannot widen what was fetched.
- **The trace** keeps every ranked list (dense, sparse, fused, reranked) for
  ``ai.answer_traces`` (FR-RES-2). It holds ids and scores, never text.
- The sparse query ORs the question's words, so a natural question ("What is the punishment
  under s. 302 PPC?") matches passages that contain only some of them; ``ts_rank_cd`` ranks
  those with more matches higher, divided by 1 + log(length) (normalisation 1, #303). Without
  it, long judgments that repeat common words ("court", "plaintiff") crowded short statute
  sections out of the top 50: on the dev set the gold section reached the sparse list for 43 of
  58 answerable questions unnormalised and 53 of 58 with it, and SRA s.42 never did unnormalised.
- **The sparse floor** (#308): a passage only the sparse search found scores at most
  1/(60 + rank) in RRF, below anything both lists rank, so a strong keyword hit could miss the
  top 20 and never reach the cross-encoder. The SRA s.42 proviso was 16th in the sparse list
  and outside the fused top 20. The sparse top ``SPARSE_FLOOR`` now always join the candidates.
  On the 58 answerable dev rows in English the gold section reached the final 8 for 56 instead
  of 55, none lost it, and the cross-encoder scored about 29 candidates instead of 20. A
  ``FUSED_K`` of 40 also found it but pushed dev-014's gold out of the final 8.
- **Extra queries** (#303, plan 0089): research can pass an LLM rewrite of the question in
  statute vocabulary. Each extra query adds a dense and a sparse list to RRF, so it only adds
  candidates; the floors, the trace and the cross-encoder still read the question. A question
  in everyday words ("can a court say I am my father's heir?") shares no words with SRA s.42,
  and neither list found it on the dev set. With the rewrite on, the dev sweep lost no row and
  gained dev-009/065/071 (en) and dev-067 (roman_ur); dev-072/073 still miss.
- **Evaluation baselines** (PRD §11, #276): ``mode="dense"`` (dense only, no fusion) and
  ``rerank=False`` switch parts off for B1. The defaults are the pipeline above.
- **Urdu** (PRD §8.3, #281): research passes the English translation of an Urdu or
  Roman-Urdu question, and every search reads it. Embedding the original missed the gold
  section on Roman Urdu (#292) and, less often, on Urdu script (#303).
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Final, Literal

from sqlalchemy import Connection, text

from caseguard_ai.ingest.embedder import Embedder
from caseguard_ai.retrieval.guard import check_corpus
from caseguard_ai.retrieval.reranker import Reranker
from caseguard_ai.retrieval.rrf import RRF_K, fuse

DENSE_K = 50
SPARSE_K = 50
FUSED_K = 20
FINAL_K = 8
# The sparse top N always join the reranker's candidates, even when RRF leaves them out of the
# top FUSED_K (#308). Equal to FUSED_K: both lists get the same reach. 0 = off.
SPARSE_FLOOR = 20
# The same for the dense list (#303): the dense top N join the candidates after the fused and
# sparse-floor ones. 0 = off. Measured on dev 2026-12-02 (plan 0087): 30 recovers dev-067 in
# Roman Urdu and dev-009 in English, but any dense floor pushes dev-014's gold out of the
# final 8, so it stays off. `eval:sweep --dense-floor` re-measures it.
DENSE_FLOOR = 0

# ts_rank_cd normalisation: divide by 1 + log(document length) (#303).
SPARSE_RANK_NORMALISATION: Final = 1

RetrievalMode = Literal["dense", "hybrid"]
DENSE: Final = "dense"
HYBRID: Final = "hybrid"

CORPUS = "corpus"
CASE = "case"

Key = tuple[str, uuid.UUID]  # (origin, chunk id): corpus and case chunks live in two tables


@dataclass(frozen=True)
class Scope:
    """The ai.v1 Scope, resolved by apps/api. Never widened here."""

    user_id: uuid.UUID
    account_id: uuid.UUID
    allowed_case_ids: tuple[uuid.UUID, ...] = ()


@dataclass(frozen=True)
class Passage:
    origin: str  # "corpus" or "case"
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    text: str
    locator: str | None
    section_id: str | None
    headnote_only: bool
    third_party: bool
    title: str | None = None
    official_url: str | None = None
    kind: str | None = None
    case_id: uuid.UUID | None = None
    rerank_score: float = 0.0
    retrieved_at: datetime | None = None  # corpus only: when the source was last fetched
    graph_provenance: dict[str, Any] | None = None


@dataclass
class Retrieval:
    passages: list[Passage]
    dense: list[dict[str, Any]] = field(default_factory=list)
    sparse: list[dict[str, Any]] = field(default_factory=list)
    fused: list[dict[str, Any]] = field(default_factory=list)
    reranked: list[dict[str, Any]] = field(default_factory=list)
    graph: dict[str, Any] | None = None
    tracks: dict[str, Any] | None = None

    def trace(self) -> dict[str, list[dict[str, Any]]]:
        """The four ranked-list columns stored directly on ``ai.answer_traces`` (ids and scores only).
        ``graph`` and ``tracks`` metadata are stored under ``ai.answer_traces.models``."""
        return {
            "dense": self.dense,
            "sparse": self.sparse,
            "fused": self.fused,
            "reranked": self.reranked,
        }


# ── the two searches ────────────────────────────────────────────────────────────────────────

# The case branch carries the scope predicate. With no allowed cases it matches nothing.
# The corpus branch carries the "law as of" predicate (FR-RES-11), before its LIMIT so a date
# never returns fewer passages: judgments decided after :as_of are left out; statutes, and
# judgments with no known decision date, stay in. A NULL :as_of leaves the branch unchanged.
# :kinds, when set, keeps only those document kinds (precedent search: judgments only, #210);
# NULL, as research passes it, leaves the branch unchanged.
_DENSE = text(
    """
    (SELECT 'corpus' AS origin, c.id, c.embedding <=> CAST(:q AS vector) AS distance
       FROM corpus.chunks c JOIN corpus.documents d ON d.id = c.document_id
      WHERE c.embedding IS NOT NULL
        AND (CAST(:as_of AS date) IS NULL OR d.kind <> 'judgment' OR d.decided_on IS NULL
             OR d.decided_on <= CAST(:as_of AS date))
        AND (CAST(:kinds AS text[]) IS NULL OR d.kind = ANY(CAST(:kinds AS text[])))
      ORDER BY distance LIMIT :k)
    UNION ALL
    (SELECT 'case' AS origin, cc.id, cc.embedding <=> CAST(:q AS vector) AS distance
       FROM ai.case_chunks cc
      WHERE cc.embedding IS NOT NULL
        AND cc.user_id = CAST(:user_id AS uuid)
        AND cc.case_id = ANY(CAST(:case_ids AS uuid[]))
      ORDER BY distance LIMIT :k)
    ORDER BY distance, origin, id
    LIMIT :k
    """
)

_SPARSE = text(
    """
    WITH q AS (SELECT to_tsquery('english', :tsq) AS query)
    (SELECT 'corpus' AS origin, c.id, ts_rank_cd(c.tsv, q.query, CAST(:norm AS integer)) AS rank
       FROM corpus.chunks c JOIN corpus.documents d ON d.id = c.document_id, q
      WHERE c.tsv @@ q.query
        AND (CAST(:as_of AS date) IS NULL OR d.kind <> 'judgment' OR d.decided_on IS NULL
             OR d.decided_on <= CAST(:as_of AS date))
        AND (CAST(:kinds AS text[]) IS NULL OR d.kind = ANY(CAST(:kinds AS text[])))
      ORDER BY rank DESC LIMIT :k)
    UNION ALL
    (SELECT 'case' AS origin, cc.id, ts_rank_cd(cc.tsv, q.query, CAST(:norm AS integer)) AS rank
       FROM ai.case_chunks cc, q
      WHERE cc.tsv @@ q.query
        AND cc.user_id = CAST(:user_id AS uuid)
        AND cc.case_id = ANY(CAST(:case_ids AS uuid[]))
      ORDER BY rank DESC LIMIT :k)
    ORDER BY rank DESC, origin, id
    LIMIT :k
    """
)

_CORPUS_PASSAGES = text(
    """
    SELECT c.id AS chunk_id, c.document_id, c.text, c.locator, c.section_id, c.headnote_only,
           c.third_party, d.title, d.official_url, d.kind, d.retrieved_at
      FROM corpus.chunks c JOIN corpus.documents d ON d.id = c.document_id
     WHERE c.id = ANY(CAST(:ids AS uuid[]))
    """
)

# Fetched again under the same scope predicate: an id alone never unlocks a case chunk.
_CASE_PASSAGES = text(
    """
    SELECT cc.id AS chunk_id, cc.document_id, cc.case_id, cc.text, cc.locator
      FROM ai.case_chunks cc
     WHERE cc.id = ANY(CAST(:ids AS uuid[]))
       AND cc.user_id = CAST(:user_id AS uuid)
       AND cc.case_id = ANY(CAST(:case_ids AS uuid[]))
    """
)


def ts_query(question: str) -> str:
    """The question's words ORed for ``to_tsquery``. Only letters and digits get through, so the
    question can never inject tsquery syntax. Stop words are dropped by Postgres itself."""
    words = dict.fromkeys(re.findall(r"[^\W_]+", question.lower()))
    return " | ".join(words)


def _scope_params(scope: Scope) -> dict[str, Any]:
    return {
        "user_id": str(scope.user_id),
        "case_ids": [str(c) for c in scope.allowed_case_ids],
    }


def _kinds(kinds: Sequence[str] | None) -> list[str] | None:
    return None if kinds is None else list(kinds)


def _vector(values: Sequence[float]) -> str:
    return "[" + ",".join(repr(float(v)) for v in values) + "]"


def dense_search(
    conn: Connection,
    query_vector: Sequence[float],
    scope: Scope,
    k: int = DENSE_K,
    law_as_of: date | None = None,
    kinds: Sequence[str] | None = None,
) -> list[tuple[Key, float]]:
    params = {
        "q": _vector(query_vector),
        "k": k,
        "as_of": law_as_of,
        "kinds": _kinds(kinds),
        **_scope_params(scope),
    }
    if law_as_of is None and kinds is None:
        rows = conn.execute(_DENSE, params).all()
    else:
        # The HNSW index applies the date (or kind) filter to the neighbours it found, so a
        # filter could return fewer than k. An iterative scan (pgvector 0.8) keeps going, in exact distance
        # order, until k rows pass. Transaction-local, and switched off again straight after.
        conn.execute(text("SELECT set_config('hnsw.iterative_scan', 'strict_order', true)"))
        rows = conn.execute(_DENSE, params).all()
        conn.execute(text("SELECT set_config('hnsw.iterative_scan', 'off', true)"))
    return [((r.origin, r.id), 1.0 - float(r.distance)) for r in rows]


def sparse_search(
    conn: Connection,
    question: str,
    scope: Scope,
    k: int = SPARSE_K,
    law_as_of: date | None = None,
    kinds: Sequence[str] | None = None,
) -> list[tuple[Key, float]]:
    query = ts_query(question)
    if not query:
        return []
    params = {
        "tsq": query,
        "norm": SPARSE_RANK_NORMALISATION,
        "k": k,
        "as_of": law_as_of,
        "kinds": _kinds(kinds),
        **_scope_params(scope),
    }
    rows = conn.execute(_SPARSE, params).all()
    return [((r.origin, r.id), float(r.rank)) for r in rows]


def _passages(conn: Connection, keys: Sequence[Key], scope: Scope) -> dict[Key, Passage]:
    out: dict[Key, Passage] = {}
    corpus_ids = [str(i) for origin, i in keys if origin == CORPUS]
    case_ids = [str(i) for origin, i in keys if origin == CASE]
    if corpus_ids:
        for r in conn.execute(_CORPUS_PASSAGES, {"ids": corpus_ids}).mappings():
            out[(CORPUS, r["chunk_id"])] = Passage(origin=CORPUS, **r)
    if case_ids:
        rows = conn.execute(_CASE_PASSAGES, {"ids": case_ids, **_scope_params(scope)})
        for r in rows.mappings():
            out[(CASE, r["chunk_id"])] = Passage(
                origin=CASE,
                chunk_id=r["chunk_id"],
                document_id=r["document_id"],
                case_id=r["case_id"],
                text=r["text"],
                locator=r["locator"],
                section_id=None,
                headnote_only=False,
                third_party=False,
            )
    return out


def _listed(ranked: Sequence[tuple[Key, float]]) -> list[dict[str, Any]]:
    return [
        {"rank": rank, "origin": key[0], "chunkId": str(key[1]), "score": round(score, 6)}
        for rank, (key, score) in enumerate(ranked, start=1)
    ]


def _with_floor(
    fused: list[tuple[Key, float]],
    fused_all: list[tuple[Key, float]],
    ranked: list[tuple[Key, float]],
    floor: int,
) -> list[tuple[Key, float]]:
    """``fused`` plus the top ``floor`` of ``ranked`` it lacks, in ``ranked`` order, each with
    its own RRF score."""
    have = {key for key, _ in fused}
    scores = dict(fused_all)
    return fused + [(key, scores[key]) for key, _ in ranked[:floor] if key not in have]


# ── the pipeline ────────────────────────────────────────────────────────────────────────────


def retrieve(
    conn: Connection,
    question: str,
    scope: Scope,
    embedder: Embedder,
    reranker: Reranker,
    *,
    dense_k: int = DENSE_K,
    sparse_k: int = SPARSE_K,
    fused_k: int = FUSED_K,
    final_k: int = FINAL_K,
    sparse_floor: int = SPARSE_FLOOR,
    dense_floor: int = DENSE_FLOOR,
    extra_queries: Sequence[str] = (),
    law_as_of: date | None = None,
    kinds: Sequence[str] | None = None,
    mode: RetrievalMode = HYBRID,
    rerank: bool = True,
    graph_expander: Any | None = None,
) -> Retrieval:
    """The best ``final_k`` passages for ``question`` within ``scope``, best first. With
    ``law_as_of``, judgments decided after that date are left out (FR-RES-11). With ``kinds``,
    only corpus documents of those kinds are searched (precedent search, #210).

    ``mode`` and ``rerank`` exist for the evaluation baselines (PRD §11, #276); the defaults
    are the production pipeline. ``mode="dense"`` runs no sparse search and no fusion: the
    dense list is the candidate list. ``rerank=False`` keeps the candidates in their ranked
    order instead of scoring them with the cross-encoder.

    ``extra_queries`` (#303) are other wordings of the question, such as the statute-vocabulary
    rewrite. In hybrid mode each adds a dense and a sparse list to the fusion, so it can only
    add candidates; the floors, the trace's dense and sparse lists, and the cross-encoder all
    use ``question``. Dense mode ignores them."""
    check_corpus(conn, embedder)
    extras = [q for q in extra_queries if q.strip() and q.strip() != question.strip()]
    query_vector, *extra_vectors = embedder.embed([question, *extras])
    dense = dense_search(conn, query_vector, scope, dense_k, law_as_of, kinds)
    sparse: list[tuple[Key, float]] = []
    fused: list[tuple[Key, float]] = []
    if mode == DENSE:
        ranked = dense[:fused_k] if rerank else dense
    else:
        sparse = sparse_search(conn, question, scope, sparse_k, law_as_of, kinds)
        lists = [dense, sparse]
        for extra, vector in zip(extras, extra_vectors, strict=True):
            lists.append(dense_search(conn, vector, scope, dense_k, law_as_of, kinds))
            lists.append(sparse_search(conn, extra, scope, sparse_k, law_as_of, kinds))
        fused_all = fuse([[key for key, _ in ranked] for ranked in lists], k=RRF_K)
        fused = fused_all[:fused_k]
        if sparse_floor:
            # A strong sparse-only hit scores at most 1/(60 + rank) in RRF, below anything both
            # lists rank, so it can miss the top fused_k (#308). The sparse top `sparse_floor`
            # join the candidates anyway, after the fused ones, with their own RRF score.
            fused = _with_floor(fused, fused_all, sparse, sparse_floor)
        if dense_floor:
            # A paraphrase with no shared keywords can rank well in the dense list only (#303:
            # a Roman-Urdu question, translated, was 28th there and absent from the sparse list).
            fused = _with_floor(fused, fused_all, dense, dense_floor)
        ranked = fused
    candidates = _passages(conn, [key for key, _ in ranked], scope)
    # A ranked key with no passage could only be a case chunk outside the scope; it is dropped.
    keys = [key for key, _ in ranked if key in candidates]
    graph_trace: dict[str, Any] | None = None
    demotions: dict[Key, float] = {}
    if graph_expander is not None and keys:
        expansion = graph_expander(conn, [candidates[k] for k in keys if k[0] == CORPUS], law_as_of)
        graph_trace = expansion.trace()
        demotions = expansion.demotions
        existing = set(keys)
        for p in expansion.passages:
            k: Key = (p.origin, p.chunk_id)
            if k not in existing:
                existing.add(k)
                candidates[k] = p
                keys.append(k)
    reranked: list[tuple[Key, float]] = []
    if rerank:
        scores = reranker.score(question, [candidates[key].text for key in keys])
        adjusted = [s - demotions.get(key, 0.0) for key, s in zip(keys, scores, strict=True)]
        reranked = sorted(zip(keys, adjusted, strict=True), key=lambda pair: -pair[1])[:final_k]
        chosen = reranked
    else:
        # No cross-encoder, so no rerank score: the passages keep their ranked order.
        chosen = [(key, 0.0) for key in keys[:final_k]]
    passages = [
        Passage(**{**candidates[key].__dict__, "rerank_score": score}) for key, score in chosen
    ]
    return Retrieval(
        passages=passages,
        dense=_listed(dense),
        sparse=_listed(sparse),
        fused=_listed(fused),
        reranked=_listed(reranked),
        graph=graph_trace,
    )
