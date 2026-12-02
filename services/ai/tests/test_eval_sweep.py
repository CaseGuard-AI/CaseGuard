"""The retrieval sweep's pure parts (#308): gold ranks, the per-variant summary, the CLI."""

from __future__ import annotations

import argparse

import pytest

from caseguard_ai.eval.sweep import Result, format_results, gold_rank, parse_args, summarise

GOLD = {("SRA", "42")}
KEYS = {"a": ("CPC", "9"), "b": ("SRA", "42"), "c": ("SRA", "42")}


def test_gold_rank_is_the_first_gold_chunk_one_based() -> None:
    assert gold_rank(["a", "b", "c"], KEYS, GOLD) == 2
    assert gold_rank(["a"], KEYS, GOLD) is None
    assert gold_rank(["unknown", "c"], KEYS, GOLD) == 2  # a chunk with no key is skipped
    assert gold_rank([], KEYS, GOLD) is None


def _r(row: str, k: int, floor: int, final: int | None, candidates: int = 20) -> Result:
    return Result(
        id=row,
        language="en",
        fused_k=k,
        sparse_floor=floor,
        ranks={"dense": 1, "sparse": 2, "fused": 1, "rerank": final, "final": final},
        candidates=candidates,
    )


RESULTS = [
    _r("dev-014", 20, 0, 7),
    _r("dev-062", 20, 0, None),
    _r("dev-014", 40, 0, None, 40),
    _r("dev-062", 40, 0, 1, 40),
    _r("dev-014", 20, 20, 8, 26),
    _r("dev-062", 20, 20, 1, 30),
]


def test_variants_are_named_by_fused_k_and_floor() -> None:
    assert [r.variant for r in RESULTS[::2]] == ["k20", "k40", "k20+s20"]


def test_summary_counts_and_lost_or_gained_rows_against_the_first_variant() -> None:
    s = summarise(RESULTS)
    assert list(s) == ["k20", "k40", "k20+s20"]
    assert s["k20"]["found"]["final"] == 1
    assert (s["k20"]["lost"], s["k20"]["gained"]) == ([], [])
    assert (s["k40"]["lost"], s["k40"]["gained"]) == (["dev-014/en"], ["dev-062/en"])
    assert (s["k20+s20"]["lost"], s["k20+s20"]["gained"]) == ([], ["dev-062/en"])
    assert s["k20+s20"]["candidates"] == 28.0


def test_the_table_has_a_row_per_question_and_a_summary_per_variant() -> None:
    out = format_results(RESULTS)
    assert "k20:cand/rr" in out and "k20+s20:cand/rr" in out
    assert "lost ['dev-014/en']" in out
    assert out.count("dev-062   en") == 1


def test_the_cli_parses_lists_and_refuses_bad_values() -> None:
    args = parse_args(["--", "--fused-k", "40,20,20", "--sparse-floor", "0,20"])
    assert (args.fused_k, args.sparse_floor) == ([20, 40], [0, 20])
    for bad in (["--fused-k", "5"], ["--fused-k", "x"], ["--sparse-floor", "-1"]):
        with pytest.raises(SystemExit):
            parse_args(bad)
    assert isinstance(parse_args([]), argparse.Namespace)
    assert parse_args(["--dense-floor", "30,0"]).dense_floor == [0, 30]
    with pytest.raises(SystemExit):
        parse_args(["--dense-floor", "-1"])


def test_the_variant_names_both_floors() -> None:
    r = _r("dev-067", 20, 20, 1)
    assert r.variant == "k20+s20"
    r.dense_floor = 30
    assert r.variant == "k20+s20+d30"
    r.rewrite = True
    assert r.variant == "k20+s20+d30+rw"


def test_the_cli_takes_a_rewrite_switch() -> None:
    assert parse_args(["--rewrite", "1,0"]).rewrite == [False, True]
    assert parse_args([]).rewrite == [False]
    for bad in (["--rewrite", "2"], ["--rewrite", "x"]):
        with pytest.raises(SystemExit):
            parse_args(bad)
