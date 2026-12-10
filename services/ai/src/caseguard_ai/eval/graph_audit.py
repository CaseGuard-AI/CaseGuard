"""Read-only Knowledge Graph audit & 50-edge manual audit sampler (plan 0093, Runtime 2).

uv run --no-sync python -m caseguard_ai.eval.graph_audit --out graph_audit.json
"""

from __future__ import annotations

import argparse
import statistics
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import Connection, create_engine, text

from caseguard_ai.config import DatabaseSettings
from caseguard_ai.eval.manifest import assert_no_secrets
from caseguard_ai.graph.expand import EXPANSION_EDGE_TYPES
from caseguard_ai.graph.traverse import walk


def run_graph_audit(conn: Connection, *, sample_edges: int = 50) -> dict[str, Any]:
    entities_by_type = {
        r["type"]: int(r["n"])
        for r in conn.execute(
            text("SELECT type, count(*) AS n FROM corpus.graph_entities GROUP BY type ORDER BY 1")
        ).mappings()
    }
    edges_by_type = {
        r["type"]: int(r["n"])
        for r in conn.execute(
            text("SELECT type, count(*) AS n FROM corpus.graph_edges GROUP BY type ORDER BY 1")
        ).mappings()
    }
    quality = dict(
        conn.execute(
            text(
                """
                SELECT
                    (SELECT count(*) FROM corpus.graph_entities e
                      WHERE NOT EXISTS (
                          SELECT 1 FROM corpus.graph_edges g
                           WHERE g.src_entity = e.id OR g.dst_entity = e.id
                      )) AS disconnected_entities,
                    (SELECT count(*) FROM corpus.graph_entities WHERE ref_id IS NULL) AS unresolved_ref_entities,
                    (SELECT count(*) FROM corpus.graph_edges WHERE provenance_doc_id IS NULL) AS edges_missing_provenance,
                    (SELECT count(*) FROM corpus.graph_edges WHERE human_confirmed) AS human_confirmed_edges,
                    (SELECT count(*) FROM corpus.graph_edges) - (
                        SELECT count(*) FROM (
                            SELECT DISTINCT type, src_entity, dst_entity, provenance_doc_id
                              FROM corpus.graph_edges
                        ) d
                    ) AS duplicate_edges
                """
            )
        )
        .mappings()
        .one()
    )
    by_method = [
        dict(r)
        for r in conn.execute(
            text(
                "SELECT extraction_method, verification_status, count(*) AS n, "
                "round(avg(confidence)::numeric, 3)::float AS avg_conf "
                "FROM corpus.graph_edges GROUP BY 1, 2 ORDER BY n DESC"
            )
        ).mappings()
    ]
    amendment_rows = int(
        conn.execute(text("SELECT count(*) FROM corpus.amendment_events")).scalar_one()
    )

    # Traversal latency benchmark on up to 20 connected seed entities (depth 1 & depth 2).
    seeds = [
        r[0]
        for r in conn.execute(text("SELECT DISTINCT src_entity FROM corpus.graph_edges LIMIT 20"))
    ]
    lat_d1: list[float] = []
    lat_d2: list[float] = []
    for s in seeds:
        t0 = time.perf_counter()
        walk(conn, [s], EXPANSION_EDGE_TYPES, max_depth=1, through=("section", "judgment"))
        lat_d1.append((time.perf_counter() - t0) * 1000)
        t1 = time.perf_counter()
        walk(conn, [s], EXPANSION_EDGE_TYPES, max_depth=2, through=("section", "judgment"))
        lat_d2.append((time.perf_counter() - t1) * 1000)

    def _lat(xs: list[float]) -> dict[str, float | None]:
        if not xs:
            return {"n": 0, "p50_ms": None, "p95_ms": None, "max_ms": None}
        sxs = sorted(xs)
        return {
            "n": len(sxs),
            "p50_ms": round(statistics.median(sxs), 2),
            "p95_ms": round(sxs[min(len(sxs) - 1, round(0.95 * (len(sxs) - 1)))], 2),
            "max_ms": round(max(sxs), 2),
        }

    sampled = [
        dict(r)
        for r in conn.execute(
            text(
                """
                SELECT g.id::text AS edge_id, g.type, s.type AS src_type, s.label AS src_label,
                       d.type AS dst_type, d.label AS dst_label,
                       g.extraction_method, g.confidence, g.verification_status,
                       g.human_confirmed, g.provenance_doc_id::text
                  FROM corpus.graph_edges g
                  JOIN corpus.graph_entities s ON s.id = g.src_entity
                  JOIN corpus.graph_entities d ON d.id = g.dst_entity
                 ORDER BY md5(g.id::text)
                 LIMIT :k
                """
            ),
            {"k": sample_edges},
        ).mappings()
    ]

    return {
        "audited_at": datetime.now(UTC).isoformat(),
        "read_only": True,
        "entities_total": sum(entities_by_type.values()),
        "entities_by_type": entities_by_type,
        "edges_total": sum(edges_by_type.values()),
        "edges_by_type": edges_by_type,
        "quality": quality,
        "extraction_and_verification_breakdown": by_method,
        "amendment_events_table_rows": amendment_rows,
        "traversal_latency": {"depth_1": _lat(lat_d1), "depth_2": _lat(lat_d2)},
        "manual_audit_edge_sample": sampled,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Read-only PostgreSQL Knowledge Graph audit")
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--sample-edges", type=int, default=50)
    args = parser.parse_args(argv)
    engine = create_engine(DatabaseSettings().sqlalchemy_url)
    try:
        with engine.connect() as conn:
            report = run_graph_audit(conn, sample_edges=args.sample_edges)
    finally:
        engine.dispose()
    body = assert_no_secrets(report)
    if args.out:
        args.out.write_text(body, encoding="utf-8")
    else:
        print(body)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
