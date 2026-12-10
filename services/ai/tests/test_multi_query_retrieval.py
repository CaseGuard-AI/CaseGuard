"""Unit tests for multi-query rank-based reranking aggregation & adaptive merge (plan 0093)."""

from __future__ import annotations

import uuid

from caseguard_ai.retrieval.hybrid import CASE, CORPUS, Key, Passage
from caseguard_ai.retrieval.multi_query import (
    JUDGMENT_KINDS,
    STATUTE_KINDS,
    RankAggResult,
    SplitRetrievalConfig,
    adaptive_merge,
    rank_aggregate_rerank,
)


def _passage(
    text: str,
    *,
    kind: str = "statute",
    origin: str = CORPUS,
    doc_id: uuid.UUID | None = None,
    headnote_only: bool = False,
) -> Passage:
    return Passage(
        origin=origin,
        chunk_id=uuid.uuid4(),
        document_id=doc_id or uuid.uuid4(),
        text=text,
        locator=None,
        section_id="302" if kind == "statute" else None,
        headnote_only=headnote_only,
        third_party=False,
        title="Test Doc",
        kind=kind,
    )


class _ScaleShiftedReranker:
    """Returns wildly different logit scales per query to prove rank aggregation is scale-invariant."""

    model_id = "stub/scale-shifted"

    def __init__(self, scores_by_query: dict[str, list[float]]) -> None:
        self._scores = scores_by_query

    def score(self, query: str, passages):
        return self._scores[query]


def test_statute_kinds_never_assumes_other_is_statute() -> None:
    assert "other" not in STATUTE_KINDS
    assert STATUTE_KINDS == ("statute", "rule")
    assert JUDGMENT_KINDS == ("judgment",)


def test_rank_aggregation_is_invariant_to_cross_query_logit_scale_shifts() -> None:
    p1 = _passage("Passage 1: relevant to both q0 and q1")
    p2 = _passage("Passage 2: only high logit on inflated q1")
    p3 = _passage("Passage 3: weak on both")
    k1: Key = (CORPUS, p1.chunk_id)
    k2: Key = (CORPUS, p2.chunk_id)
    k3: Key = (CORPUS, p3.chunk_id)
    by_key = {k1: p1, k2: p2, k3: p3}
    stage1 = {k1: 1, k2: 2, k3: 3}

    # q1 has artificially inflated logits (+1000), yet p1 is rank 1 on q0 (weight 1.5)
    # and rank 2 on q1 (weight 1.0), whereas p2 is rank 3 on q0 and rank 1 on q1.
    # Under uncalibrated max(), p2 (+1000) would crush p1. Under rank-based RRF, p1 wins!
    rr = _ScaleShiftedReranker(
        {
            "q0": [1.0, 0.2, 0.5],  # order: k1 (1), k3 (2), k2 (3)
            "q1": [999.0, 1000.0, 500.0],  # order: k2 (1), k1 (2), k3 (3)
        }
    )
    res = rank_aggregate_rerank(["q0", "q1"], [k1, k2, k3], by_key, rr, stage1)
    assert res.ordered_keys[0] == k1
    assert res.q0_scores[k1] == 1.0
    assert res.q0_ranks[k1] == 1


def test_adaptive_merge_zero_forced_quotas_and_doc_cap() -> None:
    statutes = [_passage(f"Statute {i}", kind="statute") for i in range(6)]
    shared_doc = uuid.uuid4()
    judgments = [
        _passage("J1 good", kind="judgment", doc_id=shared_doc),
        _passage("J2 good same doc", kind="judgment", doc_id=shared_doc),
        _passage("J3 good same doc exceeds cap", kind="judgment", doc_id=shared_doc),
        _passage("J4 low score irrelevant", kind="judgment"),
        _passage("J5 headnote stub penalized", kind="judgment", headnote_only=True),
    ]
    by_key = {(CORPUS, p.chunk_id): p for p in (*statutes, *judgments)}
    s_keys = [(CORPUS, p.chunk_id) for p in statutes]
    j_keys = [(CORPUS, p.chunk_id) for p in judgments]

    s_agg = RankAggResult(
        s_keys,
        {k: 0.05 - i * 0.001 for i, k in enumerate(s_keys)},
        {k: 5.0 - i * 0.1 for i, k in enumerate(s_keys)},
        {k: i + 1 for i, k in enumerate(s_keys)},
    )
    j_scores = {
        j_keys[0]: 4.5,  # eligible (diff from 5.0 is 0.5 <= 3.0)
        j_keys[1]: 4.0,  # eligible (2nd chunk of shared_doc)
        j_keys[2]: 3.9,  # blocked by MAX_CHUNKS_PER_JUDGMENT = 2
        j_keys[3]: -1.0,  # blocked by JUDGMENT_MIN_SCORE = 0.0
        j_keys[4]: 1.0,  # headnote penalty 1.5 -> -0.5 < 0.0 -> blocked
    }
    j_agg = RankAggResult(
        j_keys,
        {k: 0.04 - i * 0.001 for i, k in enumerate(j_keys)},
        j_scores,
        {k: i + 1 for i, k in enumerate(j_keys)},
    )
    empty_case = RankAggResult([], {}, {}, {})

    chosen = adaptive_merge(
        s_agg,
        j_agg,
        empty_case,
        by_key,
        query_type="incident_scenario",
        cfg=SplitRetrievalConfig(final_k=8),
    )
    chosen_keys = [k for k, _ in chosen]
    assert len(chosen_keys) == 8
    assert j_keys[0] in chosen_keys and j_keys[1] in chosen_keys
    assert j_keys[2] not in chosen_keys  # doc cap enforced
    assert j_keys[3] not in chosen_keys  # irrelevant filtered out
    assert j_keys[4] not in chosen_keys  # penalized headnote filtered out
    assert sum(1 for k in chosen_keys if k in s_keys) == 6


def test_adaptive_merge_empty_statute_track_backfills_eligible_judgments() -> None:
    judgments = [_passage(f"J{i}", kind="judgment") for i in range(4)]
    case_p = _passage("Case doc", kind="other", origin=CASE)
    by_key = {(CORPUS, p.chunk_id): p for p in judgments}
    c_key: Key = (CASE, case_p.chunk_id)
    by_key[c_key] = case_p
    j_keys = [(CORPUS, p.chunk_id) for p in judgments]

    empty_s = RankAggResult([], {}, {}, {})
    j_agg = RankAggResult(
        j_keys,
        {k: 0.04 - i * 0.001 for i, k in enumerate(j_keys)},
        {k: 2.0 for k in j_keys},
        {k: i + 1 for i, k in enumerate(j_keys)},
    )
    c_agg = RankAggResult([c_key], {c_key: 0.03}, {c_key: 3.0}, {c_key: 1})

    chosen = adaptive_merge(
        empty_s,
        j_agg,
        c_agg,
        by_key,
        query_type="direct_statute",
        cfg=SplitRetrievalConfig(final_k=5),
    )
    assert len(chosen) == 5
    assert c_key == chosen[0][0]
    assert sum(1 for k, _ in chosen if k in j_keys) == 4
