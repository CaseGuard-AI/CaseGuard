"""Retrieval-only sweep: where the gold section ranks in each list, per dev row (#303, #308).

    pnpm eval:sweep                                   # English, FUSED_K as configured
    pnpm eval:sweep -- --fused-k 20,30,40             # compare candidate-list sizes
    pnpm eval:sweep -- --ids dev-062 --fused-k 20,40
    pnpm eval:sweep -- --language ur --providers nvidia-nim   # translated first, as research does

For each answerable dev row with a gold section, it runs ``hybrid.retrieve`` the way research
does and reports the gold section's rank in the dense, sparse, fused and final lists. Nothing
is generated, except the English translation of an Urdu or Roman-Urdu phrasing. The held-out
split is never read: tune on dev only (PRD §11).
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from sqlalchemy import text

from caseguard_ai.eval.run import (
    EVAL_ACCOUNT,
    EVAL_USER,
    PHRASINGS,
    _ids,
    _providers,
    act_of_title,
    gold_keys,
    load_rows,
    question_for,
    section_key,
)
from caseguard_ai.retrieval import hybrid
from caseguard_ai.retrieval.hybrid import Scope

LISTS = ("dense", "sparse", "fused", "final")

_KEYS = text(
    """
    SELECT c.id, d.title, c.section_id
      FROM corpus.chunks c JOIN corpus.documents d ON d.id = c.document_id
     WHERE c.id = ANY(CAST(:ids AS uuid[]))
    """
)


def gold_rank(
    chunk_ids: Sequence[str],
    keys: Mapping[str, tuple[str | None, str | None]],
    gold: set[tuple[str, str]],
) -> int | None:
    """The 1-based rank of the first chunk whose (act, section) is a gold section, or None."""
    for rank, chunk_id in enumerate(chunk_ids, start=1):
        if keys.get(chunk_id) in gold:
            return rank
    return None


@dataclass
class Result:
    id: str
    language: str
    fused_k: int
    ranks: dict[str, int | None] = field(default_factory=dict)
    question_en: str | None = None


def summarise(results: Sequence[Result]) -> dict[int, dict[str, Any]]:
    """Per fused_k: how many rows have gold in each list, and which rows lose or gain it in
    the final list against the smallest fused_k."""
    by_k: dict[int, dict[tuple[str, str], Result]] = {}
    for r in results:
        by_k.setdefault(r.fused_k, {})[(r.id, r.language)] = r
    base_k = min(by_k)
    out: dict[int, dict[str, Any]] = {}
    for k, rows in sorted(by_k.items()):
        found = {name: sum(r.ranks.get(name) is not None for r in rows.values()) for name in LISTS}
        lost, gained = [], []
        for key, r in rows.items():
            before = by_k[base_k].get(key)
            if before is None:
                continue
            was, now = before.ranks.get("final") is not None, r.ranks.get("final") is not None
            if was and not now:
                lost.append("/".join(key))
            if now and not was:
                gained.append("/".join(key))
        out[k] = {"rows": len(rows), "found": found, "lost": sorted(lost), "gained": sorted(gained)}
    return out


def _cell(rank: int | None) -> str:
    return "-" if rank is None else str(rank)


def format_results(results: Sequence[Result]) -> str:
    ks = sorted({r.fused_k for r in results})
    lines = ["id        lang      dense sparse " + " ".join(f"fused@{k} final@{k}" for k in ks)]
    rows: dict[tuple[str, str], dict[int, Result]] = {}
    for r in results:
        rows.setdefault((r.id, r.language), {})[r.fused_k] = r
    for (row_id, language), per_k in rows.items():
        first = per_k[ks[0]]
        cells = " ".join(
            f"{_cell(per_k[k].ranks.get('fused')):>{len(f'fused@{k}')}} "
            f"{_cell(per_k[k].ranks.get('final')):>{len(f'final@{k}')}}"
            for k in ks
            if k in per_k
        )
        lines.append(
            f"{row_id:<9} {language:<9} {_cell(first.ranks.get('dense')):>5} "
            f"{_cell(first.ranks.get('sparse')):>6} {cells}"
        )
    lines.append("")
    for k, s in summarise(results).items():
        found = "  ".join(f"{name} {s['found'][name]}/{s['rows']}" for name in LISTS)
        lines.append(f"fused_k={k}: {found}")
        if s["lost"] or s["gained"]:
            lines.append(f"  vs fused_k={ks[0]}: lost {s['lost'] or '-'}  gained {s['gained'] or '-'}")
    return "\n".join(lines)


def sweep(
    rows: Iterable[dict[str, Any]],
    *,
    engine: Any,
    embedder: Any,
    reranker: Any,
    fused_ks: Sequence[int],
    language: str | None = None,
    translate_question: Any = None,
) -> list[Result]:
    """Retrieve every row at every fused_k. ``translate_question(row)`` gives the English
    question for an Urdu or Roman-Urdu phrasing (research searches the translation)."""
    scope = Scope(user_id=EVAL_USER, account_id=EVAL_ACCOUNT)
    results: list[Result] = []
    for row in rows:
        gold = gold_keys(row)
        question = row["question"]
        if language:
            question = translate_question(row)
        as_of = date.fromisoformat(row["as_of"]) if row.get("as_of") else None
        for k in fused_ks:
            with engine.connect() as conn:
                found = hybrid.retrieve(
                    conn, question, scope, embedder, reranker, fused_k=k, law_as_of=as_of
                )
                lists = {
                    "dense": [x["chunkId"] for x in found.dense],
                    "sparse": [x["chunkId"] for x in found.sparse],
                    "fused": [x["chunkId"] for x in found.fused],
                    "final": [str(p.chunk_id) for p in found.passages],
                }
                ids = list(dict.fromkeys(i for chunk_ids in lists.values() for i in chunk_ids))
                keys = {
                    str(r.id): (act_of_title(r.title), section_key(r.section_id))
                    for r in conn.execute(_KEYS, {"ids": ids})
                }
                conn.rollback()
            result = Result(
                id=row["id"],
                language=language or "en",
                fused_k=k,
                ranks={name: gold_rank(chunk_ids, keys, gold) for name, chunk_ids in lists.items()},
                question_en=question if language else None,
            )
            results.append(result)
            print(
                f"{result.id} {result.language} fused_k={k}: "
                + " ".join(f"{n}={_cell(result.ranks[n])}" for n in LISTS),
                file=sys.stderr,
            )
    return results


def _fused_ks(value: str) -> list[int]:
    try:
        ks = sorted({int(v) for v in value.split(",") if v.strip()})
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a list of whole numbers: {value}") from None
    if not ks or ks[0] < hybrid.FINAL_K:
        raise argparse.ArgumentTypeError(f"each fused_k must be at least {hybrid.FINAL_K}")
    return ks


def parse_args(argv: list[str]) -> argparse.Namespace:
    argv = [a for a in argv if a != "--"]
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--fused-k", type=_fused_ks, default=[hybrid.FUSED_K])
    parser.add_argument("--ids", type=_ids, default=None, help="only these dev ids")
    parser.add_argument("--language", choices=list(PHRASINGS), default=None)
    parser.add_argument(
        "--providers", type=_providers, default=None, help="for --language: who translates"
    )
    parser.add_argument("--out", default=None, help="also write the results as JSON here")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    from caseguard_ai.api import deps
    from caseguard_ai.config import get_settings
    from caseguard_ai.research.answer import translate
    from caseguard_ai.research.ask_cli import build_gateway

    _, rows = load_rows(heldout=False)
    rows = [r for r in rows if r.get("answerable") and gold_keys(r)]
    if args.ids:
        wanted = set(args.ids)
        rows = [r for r in rows if r["id"] in wanted]
    if args.language:
        rows = [r for r in rows if r.get(PHRASINGS[args.language])]
    if not rows:
        print("no matching answerable dev rows", file=sys.stderr)
        return 2

    translate_question = None
    if args.language:
        gateway = build_gateway(get_settings())

        def translate_question(row: dict[str, Any]) -> str:
            q = question_for(row, args.providers, args.language)
            english, _ = translate(gateway, q, args.language)
            return english

    started = time.perf_counter()
    results = sweep(
        rows,
        engine=deps.get_engine(),
        embedder=deps.get_embedder(),
        reranker=deps.get_reranker(),
        fused_ks=args.fused_k,
        language=args.language,
        translate_question=translate_question,
    )
    print(format_results(results))
    print(f"\n{len(rows)} rows in {time.perf_counter() - started:.0f} s")
    if args.out:
        payload = {
            "run": str(uuid.uuid4()),
            "fused_k": args.fused_k,
            "language": args.language or "en",
            "summary": {str(k): v for k, v in summarise(results).items()},
            "results": [r.__dict__ for r in results],
        }
        Path(args.out).write_text(json.dumps(payload, indent=1, ensure_ascii=False), "utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
