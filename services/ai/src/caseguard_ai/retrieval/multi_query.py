"""Multi-query retrieval, per-query rank-aggregated reranking & adaptive track merge (plan 0093).

Replaces unvalidated cross-query ``max(rr(q_a), rr(q_b))`` logit mixing with:
1. Per-query dense(50) + sparse(50) hybrid retrieval fused via Stage-1 RRF (k=60) + q_0 sparse floor.
2. Optional Knowledge Graph expansion/constraint (public corpus only, FR-CASE-6) injected BEFORE
   Stage-2 reranking so graph-derived candidates never bypass reranking or trust checks.
3. Per-query cross-encoder reranking aggregated strictly via weighted RRF over per-query ranks
   (``k_rr = 60``, ``w_0 = 1.5`` on ``q_0``, ``w_r = 1.0`` on focused issue queries) with
   deterministic tie-breaking ``(agg_rank_score DESC, rank_q0 ASC, stage1_rank ASC, str(chunk_id) ASC)``.
4. Adaptive track merge (``final_k = 8``, zero forced quotas, ``MAX_CHUNKS_PER_JUDGMENT = 2``)
   using single-query ``q_0``-scale eligibility thresholds (calibrated per reranker; labelled
   ``uncalibrated_hypothesis`` until independently calibrated).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy import Connection

from caseguard_ai.ingest.embedder import Embedder
from caseguard_ai.retrieval.guard import check_corpus
from caseguard_ai.retrieval.hybrid import (
    CASE,
    CORPUS,
    DENSE_K,
    FINAL_K,
    FUSED_K,
    SPARSE_FLOOR,
    SPARSE_K,
    Key,
    Passage,
    Retrieval,
    Scope,
    _listed,
    _passages,
    _with_floor,
    dense_search,
    sparse_search,
)
from caseguard_ai.retrieval.reranker import Reranker
from caseguard_ai.retrieval.rrf import RRF_K, fuse

# Strictly verified legislation categories — NEVER assume 'other' is a statute.
STATUTE_KINDS: tuple[str, ...] = ("statute", "rule")
JUDGMENT_KINDS: tuple[str, ...] = ("judgment",)

STATUTE_FUSED_K = 20
STATUTE_SPARSE_FLOOR = 20
STATUTE_CANDIDATE_CAP = 40

JUDGMENT_FUSED_K = 20
JUDGMENT_SPARSE_FLOOR = 10
JUDGMENT_CANDIDATE_CAP = 30

MAX_CHUNKS_PER_JUDGMENT = 2
MAX_CASE_CHUNKS = 2

RANK_AGG_K = 60
ORIG_QUERY_WEIGHT = 1.5
EXTRA_QUERY_WEIGHT = 1.0


@dataclass(frozen=True)
class SplitRetrievalConfig:
    """Per-reranker merge & demotion settings (thresholds are hypotheses until calibrated)."""

    final_k: int = FINAL_K
    statute_fused_k: int = STATUTE_FUSED_K
    statute_sparse_floor: int = STATUTE_SPARSE_FLOOR
    statute_candidate_cap: int = STATUTE_CANDIDATE_CAP
    judgment_fused_k: int = JUDGMENT_FUSED_K
    judgment_sparse_floor: int = JUDGMENT_SPARSE_FLOOR
    judgment_candidate_cap: int = JUDGMENT_CANDIDATE_CAP
    max_chunks_per_judgment: int = MAX_CHUNKS_PER_JUDGMENT
    max_case_chunks: int = MAX_CASE_CHUNKS
    judgment_min_score: float = 0.0
    judgment_score_margin: float = 3.0
    headnote_penalty: float = 1.5
    orig_query_weight: float = ORIG_QUERY_WEIGHT
    extra_query_weight: float = EXTRA_QUERY_WEIGHT
    calibration_source: str = "uncalibrated_hypothesis"


DEFAULT_SPLIT_CONFIG = SplitRetrievalConfig()


@dataclass(frozen=True)
class RankAggResult:
    ordered_keys: list[Key]
    agg_scores: dict[Key, float]
    q0_scores: dict[Key, float]
    q0_ranks: dict[Key, int]


def rank_aggregate_rerank(
    queries: Sequence[str],
    keys: Sequence[Key],
    passages_by_key: dict[Key, Passage],
    reranker: Reranker,
    stage1_rank_map: dict[Key, int],
    *,
    k_rr: int = RANK_AGG_K,
    w_orig: float = ORIG_QUERY_WEIGHT,
    w_extra: float = EXTRA_QUERY_WEIGHT,
) -> RankAggResult:
    """Rerank ``keys`` individually against each query in ``queries`` and aggregate strictly by rank.

    ``queries[0]`` MUST be the original English question ``q_0``. Raw logits from different queries
    are NEVER compared across queries; only per-query ranks enter ``agg_scores``.
    """
    valid_keys = [k for k in keys if k in passages_by_key]
    if not valid_keys or not queries:
        return RankAggResult([], {}, {}, {})

    texts = [passages_by_key[k].text for k in valid_keys]
    agg_scores: dict[Key, float] = dict.fromkeys(valid_keys, 0.0)
    q0_scores: dict[Key, float] = {}
    q0_ranks: dict[Key, int] = {}

    for q_idx, query_text in enumerate(queries):
        raw_scores = reranker.score(query_text, texts)
        score_map = dict(zip(valid_keys, raw_scores, strict=True))
        per_q_order = sorted(
            valid_keys,
            key=lambda k: (-score_map[k], stage1_rank_map.get(k, 10**9), str(k[1])),
        )
        weight = w_orig if q_idx == 0 else w_extra
        for rank, key in enumerate(per_q_order, start=1):
            agg_scores[key] += weight / (k_rr + rank)
            if q_idx == 0:
                q0_scores[key] = score_map[key]
                q0_ranks[key] = rank

    ordered = sorted(
        valid_keys,
        key=lambda k: (
            -agg_scores[k],
            q0_ranks.get(k, 10**9),
            stage1_rank_map.get(k, 10**9),
            str(k[1]),
        ),
    )
    return RankAggResult(ordered, agg_scores, q0_scores, q0_ranks)


def adaptive_merge(
    statute_rank: RankAggResult,
    judgment_rank: RankAggResult,
    case_rank: RankAggResult,
    passages_by_key: dict[Key, Passage],
    *,
    query_type: str = "direct_statute",
    cfg: SplitRetrievalConfig = DEFAULT_SPLIT_CONFIG,
    demotions: dict[Key, float] | None = None,
) -> list[tuple[Key, float]]:
    """Combine statute, judgment, and scoped case tracks into at most ``cfg.final_k`` passages.

    Zero forced quotas: judgments enter ONLY if they pass single-query ``q_0``-scale eligibility
    (after optional headnote penalty and verified graph constraint demotion). Empty tracks backfill
    cleanly without inserting irrelevant candidates.
    """
    dem = demotions or {}
    max_judgments = 2 if query_type == "direct_statute" else 3

    def _eff_q0_statute(k: Key) -> float:
        return statute_rank.q0_scores.get(k, 0.0) - dem.get(k, 0.0)

    def _eff_q0_judgment(k: Key) -> float:
        p = passages_by_key[k]
        penalty = cfg.headnote_penalty if p.headnote_only else 0.0
        return judgment_rank.q0_scores.get(k, 0.0) - penalty - dem.get(k, 0.0)

    best_statute_q0: float | None = (
        max((_eff_q0_statute(k) for k in statute_rank.ordered_keys), default=None)
        if statute_rank.ordered_keys
        else None
    )

    # Filter eligible judgments (strictly on single-query q_0 scale) + enforce doc diversity cap.
    eligible_judgments: list[Key] = []
    doc_counts: dict[Any, int] = {}
    for k in judgment_rank.ordered_keys:
        eff = _eff_q0_judgment(k)
        if eff < cfg.judgment_min_score:
            continue
        if best_statute_q0 is not None and eff < best_statute_q0 - cfg.judgment_score_margin:
            continue
        doc_id = passages_by_key[k].document_id
        if doc_counts.get(doc_id, 0) >= cfg.max_chunks_per_judgment:
            continue
        doc_counts[doc_id] = doc_counts.get(doc_id, 0) + 1
        eligible_judgments.append(k)

    # Sort statutes applying verified demotion tie-adjust if non-zero.
    ordered_statutes = list(statute_rank.ordered_keys)
    if dem:
        ordered_statutes.sort(
            key=lambda k: (
                -(statute_rank.agg_scores.get(k, 0.0) - dem.get(k, 0.0) * 1e-3),
                statute_rank.q0_ranks.get(k, 10**9),
                str(k[1]),
            )
        )

    chosen_cases = case_rank.ordered_keys[: cfg.max_case_chunks]
    chosen_judgments = eligible_judgments[:max_judgments]
    remaining_for_statutes = max(0, cfg.final_k - len(chosen_cases) - len(chosen_judgments))
    chosen_statutes = ordered_statutes[:remaining_for_statutes]

    selected_keys: list[Key] = []
    seen: set[Key] = set()
    for bucket in (chosen_cases, chosen_statutes, chosen_judgments):
        for k in bucket:
            if k not in seen:
                seen.add(k)
                selected_keys.append(k)

    # Empty/short-track backfill: if statutes were short, backfill strictly from remaining
    # eligible judgments (still >= judgment_min_score), then remaining scoped case chunks.
    if len(selected_keys) < cfg.final_k:
        for k in eligible_judgments[len(chosen_judgments) :]:
            if len(selected_keys) >= cfg.final_k:
                break
            if k not in seen:
                seen.add(k)
                selected_keys.append(k)
    if len(selected_keys) < cfg.final_k:
        for k in case_rank.ordered_keys[len(chosen_cases) :]:
            if len(selected_keys) >= cfg.final_k:
                break
            if k not in seen:
                seen.add(k)
                selected_keys.append(k)

    # Return (key, single-query q0 score) for Passage.rerank_score transparency.
    out: list[tuple[Key, float]] = []
    for k in selected_keys[: cfg.final_k]:
        if k in statute_rank.q0_scores:
            score = _eff_q0_statute(k)
        elif k in judgment_rank.q0_scores:
            score = _eff_q0_judgment(k)
        else:
            score = case_rank.q0_scores.get(k, 0.0)
        out.append((k, score))
    return out


def _dedup_queries(question: str, extras: Sequence[str], cap: int) -> list[str]:
    out = [question.strip()]
    seen = {question.strip().lower()}
    for q in extras:
        c = q.strip()
        if not c or c.lower() in seen:
            continue
        seen.add(c.lower())
        out.append(c)
        if len(out) >= 1 + cap:
            break
    return out


def _stage1_track(
    conn: Connection,
    queries: Sequence[str],
    vectors: Sequence[Sequence[float]],
    scope: Scope,
    *,
    kinds: Sequence[str] | None,
    law_as_of: date | None,
    fused_k: int,
    sparse_floor: int,
    candidate_cap: int,
    dense_k: int = DENSE_K,
    sparse_k: int = SPARSE_K,
) -> tuple[
    list[tuple[Key, float]],
    list[tuple[Key, float]],
    list[tuple[Key, float]],
]:
    """Run Stage-1 dense(50) + sparse(50) for every query in ``queries`` and fuse via RRF."""
    dense_q0 = dense_search(conn, vectors[0], scope, dense_k, law_as_of, kinds)
    sparse_q0 = sparse_search(conn, queries[0], scope, sparse_k, law_as_of, kinds)
    lists = [dense_q0, sparse_q0]
    for q_text, vec in zip(queries[1:], vectors[1:], strict=True):
        lists.append(dense_search(conn, vec, scope, dense_k, law_as_of, kinds))
        lists.append(sparse_search(conn, q_text, scope, sparse_k, law_as_of, kinds))
    fused_all = fuse([[key for key, _ in ranked] for ranked in lists], k=RRF_K)
    fused = fused_all[:fused_k]
    if sparse_floor:
        fused = _with_floor(fused, fused_all, sparse_q0, sparse_floor)
    return dense_q0, sparse_q0, fused[:candidate_cap]


def retrieve_multi_single_pool(
    conn: Connection,
    question: str,
    scope: Scope,
    embedder: Embedder,
    reranker: Reranker,
    *,
    extra_queries: Sequence[str] = (),
    law_as_of: date | None = None,
    final_k: int = FINAL_K,
    rerank: bool = True,
    graph_expander: Any | None = None,
) -> Retrieval:
    """Config C1 (``B2+issue``): single-pool (``kinds=None``) per-query RRF + rank-aggregated rerank."""
    check_corpus(conn, embedder)
    queries = _dedup_queries(question, extra_queries, cap=4)
    vectors = embedder.embed(queries)
    dense_q0, sparse_q0, fused = _stage1_track(
        conn,
        queries,
        vectors,
        scope,
        kinds=None,
        law_as_of=law_as_of,
        fused_k=FUSED_K,
        sparse_floor=SPARSE_FLOOR,
        candidate_cap=FUSED_K + SPARSE_FLOOR,
    )
    candidates = _passages(conn, [k for k, _ in fused], scope)
    keys = [k for k, _ in fused if k in candidates]
    stage1_rank = {k: idx for idx, k in enumerate(keys, start=1)}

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
                stage1_rank[k] = len(stage1_rank) + 1
                keys.append(k)

    if rerank and keys:
        agg = rank_aggregate_rerank(queries, keys, candidates, reranker, stage1_rank)
        chosen = [
            (k, agg.q0_scores.get(k, 0.0) - demotions.get(k, 0.0))
            for k in agg.ordered_keys[:final_k]
        ]
    else:
        chosen = [(k, 0.0) for k in keys[:final_k]]

    passages = [Passage(**{**candidates[k].__dict__, "rerank_score": score}) for k, score in chosen]
    return Retrieval(
        passages=passages,
        dense=_listed(dense_q0),
        sparse=_listed(sparse_q0),
        fused=_listed(fused),
        reranked=_listed(chosen),
        graph=graph_trace,
        tracks={"mode": "single_pool_rank_agg", "query_count": len(queries)},
    )


def retrieve_split(
    conn: Connection,
    question: str,
    scope: Scope,
    embedder: Embedder,
    reranker: Reranker,
    *,
    statute_queries: Sequence[str] = (),
    judgment_queries: Sequence[str] = (),
    query_type: str = "direct_statute",
    law_as_of: date | None = None,
    rerank: bool = True,
    cfg: SplitRetrievalConfig = DEFAULT_SPLIT_CONFIG,
    graph_expander: Any | None = None,
) -> Retrieval:
    """Separate statute/rule and judgment retrieval with per-query rank aggregation & adaptive merge."""
    check_corpus(conn, embedder)
    q_statutes = _dedup_queries(question, statute_queries, cap=3)
    q_judgments = _dedup_queries(question, judgment_queries, cap=2)

    # Batch embed all unique queries in one embedder call.
    unique_queries = list(dict.fromkeys([*q_statutes, *q_judgments]))
    vec_map = dict(zip(unique_queries, embedder.embed(unique_queries), strict=True))

    s_dense, s_sparse, s_fused = _stage1_track(
        conn,
        q_statutes,
        [vec_map[q] for q in q_statutes],
        scope,
        kinds=STATUTE_KINDS,
        law_as_of=law_as_of,
        fused_k=cfg.statute_fused_k,
        sparse_floor=cfg.statute_sparse_floor,
        candidate_cap=cfg.statute_candidate_cap,
    )
    j_dense, j_sparse, j_fused = _stage1_track(
        conn,
        q_judgments,
        [vec_map[q] for q in q_judgments],
        scope,
        kinds=JUDGMENT_KINDS,
        law_as_of=law_as_of,
        fused_k=cfg.judgment_fused_k,
        sparse_floor=cfg.judgment_sparse_floor,
        candidate_cap=cfg.judgment_candidate_cap,
    )

    all_stage1_keys = list(dict.fromkeys([k for k, _ in s_fused] + [k for k, _ in j_fused]))
    candidates = _passages(conn, all_stage1_keys, scope)

    # Separate scoped private case chunks (FR-CASE-6) from public corpus tracks.
    statute_keys = [k for k, _ in s_fused if k in candidates and k[0] == CORPUS]
    judgment_keys = [k for k, _ in j_fused if k in candidates and k[0] == CORPUS]
    case_keys = list(dict.fromkeys(k for k in all_stage1_keys if k in candidates and k[0] == CASE))

    s_rank_map = {k: i for i, k in enumerate(statute_keys, start=1)}
    j_rank_map = {k: i for i, k in enumerate(judgment_keys, start=1)}
    c_rank_map = {k: i for i, k in enumerate(case_keys, start=1)}

    # Optional GraphRAG expansion (strictly public corpus seeds — never private case chunks).
    graph_trace: dict[str, Any] | None = None
    demotions: dict[Key, float] = {}
    if graph_expander is not None:
        seed_passages = [candidates[k] for k in (statute_keys[:6] + judgment_keys[:4])]
        if seed_passages:
            expansion = graph_expander(conn, seed_passages, law_as_of)
            graph_trace = expansion.trace()
            demotions = expansion.demotions
            s_seen = set(statute_keys)
            j_seen = set(judgment_keys)
            for p in expansion.passages:
                k: Key = (p.origin, p.chunk_id)
                if p.kind in STATUTE_KINDS and k not in s_seen:
                    s_seen.add(k)
                    candidates[k] = p
                    s_rank_map[k] = len(s_rank_map) + 1
                    statute_keys.append(k)
                elif p.kind in JUDGMENT_KINDS and k not in j_seen:
                    j_seen.add(k)
                    candidates[k] = p
                    j_rank_map[k] = len(j_rank_map) + 1
                    judgment_keys.append(k)

    if rerank:
        s_agg = rank_aggregate_rerank(
            q_statutes,
            statute_keys,
            candidates,
            reranker,
            s_rank_map,
            w_orig=cfg.orig_query_weight,
            w_extra=cfg.extra_query_weight,
        )
        j_agg = rank_aggregate_rerank(
            q_judgments,
            judgment_keys,
            candidates,
            reranker,
            j_rank_map,
            w_orig=cfg.orig_query_weight,
            w_extra=cfg.extra_query_weight,
        )
        c_agg = rank_aggregate_rerank(
            [question.strip()],
            case_keys,
            candidates,
            reranker,
            c_rank_map,
            w_orig=cfg.orig_query_weight,
            w_extra=cfg.extra_query_weight,
        )
        chosen = adaptive_merge(
            s_agg,
            j_agg,
            c_agg,
            candidates,
            query_type=query_type,
            cfg=cfg,
            demotions=demotions,
        )
    else:
        combined = case_keys[: cfg.max_case_chunks] + statute_keys + judgment_keys
        chosen = [(k, 0.0) for k in list(dict.fromkeys(combined))[: cfg.final_k]]

    passages = [Passage(**{**candidates[k].__dict__, "rerank_score": score}) for k, score in chosen]
    return Retrieval(
        passages=passages,
        dense=_listed(s_dense[:25] + j_dense[:25]),
        sparse=_listed(s_sparse[:25] + j_sparse[:25]),
        fused=_listed(s_fused + j_fused),
        reranked=_listed(chosen),
        graph=graph_trace,
        tracks={
            "mode": "split_rank_agg",
            "query_type": query_type,
            "statute_queries": len(q_statutes),
            "judgment_queries": len(q_judgments),
            "statute_candidates": len(statute_keys),
            "judgment_candidates": len(judgment_keys),
            "case_candidates": len(case_keys),
            "selected_statutes": sum(1 for p in passages if p.kind in STATUTE_KINDS),
            "selected_judgments": sum(1 for p in passages if p.kind in JUDGMENT_KINDS),
            "selected_case": sum(1 for p in passages if p.origin == CASE),
            "calibration_source": cfg.calibration_source,
        },
    )
