"""Read-only PostgreSQL corpus audit for isolated Runtime 2 (plan 0093).

Executes strictly read-only SELECT queries against ``corpus.*`` (never writes to any table, never
reads ``ai.case_chunks`` or ``app.*``). Produces denominator-rigorous full-corpus statistics plus
stratified sample diagnostics (never extrapolated to full corpus) as JSON.

    uv run --no-sync python -m caseguard_ai.eval.corpus_audit --out corpus_audit.json
"""

from __future__ import annotations

import argparse
import math
import random
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import Connection, create_engine, text

from caseguard_ai.config import DatabaseSettings
from caseguard_ai.eval.manifest import assert_no_secrets


def _wilson_ci95(k: int, n: int) -> list[float] | None:
    if n <= 0:
        return None
    z = 1.959963984540054
    p = k / n
    denom = 1 + z * z / n
    center = (p + z * z / (2 * n)) / denom
    half = (z * math.sqrt((p * (1 - p) + z * z / (4 * n)) / n)) / denom
    return [round(max(0.0, center - half), 4), round(min(1.0, center + half), 4)]


def run_audit(conn: Connection, *, sample_seed: int = 42) -> dict[str, Any]:
    tables = [
        "corpus.documents",
        "corpus.section_versions",
        "corpus.chunks",
        "corpus.amendment_events",
        "corpus.graph_entities",
        "corpus.graph_edges",
    ]
    table_counts: dict[str, int | None] = {}
    for tbl in tables:
        try:
            table_counts[tbl] = int(conn.execute(text(f"SELECT count(*) FROM {tbl}")).scalar_one())  # noqa: S608
        except Exception:
            conn.rollback()
            table_counts[tbl] = None

    kind_source = [
        dict(r)
        for r in conn.execute(
            text(
                "SELECT kind, source_key, count(*) AS docs "
                "FROM corpus.documents GROUP BY kind, source_key ORDER BY docs DESC"
            )
        ).mappings()
    ]

    non_judgments = [
        dict(r)
        for r in conn.execute(
            text(
                "SELECT id::text, kind, source_key, title, language, length(coalesce(full_text, '')) AS text_chars "
                "FROM corpus.documents WHERE kind <> 'judgment' ORDER BY kind, title"
            )
        ).mappings()
    ]

    # Exact 3-tier judgment breakdown.
    tier_row = (
        conn.execute(
            text(
                """
            SELECT
                count(*) AS total_judgments,
                count(*) FILTER (WHERE NOT headnote_only) AS full_text_judgments,
                count(*) FILTER (
                    WHERE headnote_only AND (
                        NULLIF(BTRIM(coalesce(summary, '')), '') IS NOT NULL
                        OR NULLIF(BTRIM(coalesce(raw->>'head_note', '')), '') IS NOT NULL
                    )
                ) AS headnote_with_text,
                count(*) FILTER (
                    WHERE headnote_only
                      AND NULLIF(BTRIM(coalesce(summary, '')), '') IS NULL
                      AND NULLIF(BTRIM(coalesce(raw->>'head_note', '')), '') IS NULL
                ) AS metadata_only_stubs
              FROM corpus.documents
             WHERE kind = 'judgment'
            """
            )
        )
        .mappings()
        .one()
    )
    total_j = int(tier_row["total_judgments"])
    tiers = {
        "denominator": total_j,
        "measurement_method": "full_corpus_sql_scan",
        "full_text": int(tier_row["full_text_judgments"]),
        "headnote_with_text": int(tier_row["headnote_with_text"]),
        "metadata_only_stubs": int(tier_row["metadata_only_stubs"]),
        "shares": {
            "full_text": round(int(tier_row["full_text_judgments"]) / total_j, 4)
            if total_j
            else 0.0,
            "headnote_with_text": round(int(tier_row["headnote_with_text"]) / total_j, 4)
            if total_j
            else 0.0,
            "metadata_only_stubs": round(int(tier_row["metadata_only_stubs"]) / total_j, 4)
            if total_j
            else 0.0,
        },
    }

    completeness = dict(
        conn.execute(
            text(
                """
                SELECT
                    count(*) AS total_docs,
                    count(*) FILTER (WHERE NULLIF(BTRIM(coalesce(title, '')), '') IS NULL) AS missing_title,
                    count(*) FILTER (WHERE NULLIF(BTRIM(coalesce(citation, '')), '') IS NULL AND kind = 'judgment') AS missing_citation_judgments,
                    count(*) FILTER (WHERE NULLIF(BTRIM(coalesce(court, '')), '') IS NULL AND kind = 'judgment') AS missing_court_judgments,
                    count(*) FILTER (WHERE decided_on IS NULL AND kind = 'judgment') AS missing_date_judgments,
                    count(*) FILTER (WHERE NULLIF(BTRIM(coalesce(official_url, '')), '') IS NULL) AS missing_official_url,
                    count(*) FILTER (WHERE NULLIF(BTRIM(coalesce(full_text, '')), '') IS NULL) AS missing_full_text,
                    count(*) - count(DISTINCT content_hash) AS duplicate_doc_hashes
                  FROM corpus.documents
                """
            )
        )
        .mappings()
        .one()
    )

    chunk_stats = dict(
        conn.execute(
            text(
                """
                SELECT
                    count(*) AS total_chunks,
                    count(*) FILTER (WHERE length(BTRIM(text)) = 0) AS empty_chunks,
                    count(*) FILTER (WHERE length(BTRIM(text)) < 20) AS near_empty_chunks,
                    count(*) FILTER (WHERE embedding IS NULL) AS missing_embeddings,
                    min(length(text)) AS min_chars,
                    round(avg(length(text))::numeric, 1)::float AS mean_chars,
                    percentile_cont(0.5) WITHIN GROUP (ORDER BY length(text))::float AS median_chars,
                    percentile_cont(0.95) WITHIN GROUP (ORDER BY length(text))::float AS p95_chars,
                    max(length(text)) AS max_chars
                  FROM corpus.chunks
                """
            )
        )
        .mappings()
        .one()
    )

    courts = [
        dict(r)
        for r in conn.execute(
            text(
                "SELECT coalesce(court, '<NULL>') AS court, count(*) AS docs "
                "FROM corpus.documents WHERE kind = 'judgment' GROUP BY 1 ORDER BY docs DESC LIMIT 25"
            )
        ).mappings()
    ]
    languages = [
        dict(r)
        for r in conn.execute(
            text(
                "SELECT coalesce(language, '<NULL>') AS language, count(*) AS docs FROM corpus.documents GROUP BY 1 ORDER BY docs DESC"
            )
        ).mappings()
    ]
    years = [
        dict(r)
        for r in conn.execute(
            text(
                "SELECT EXTRACT(YEAR FROM decided_on)::int AS year, count(*) AS docs "
                "FROM corpus.documents WHERE kind = 'judgment' AND decided_on IS NOT NULL "
                "GROUP BY 1 ORDER BY 1 DESC LIMIT 40"
            )
        ).mappings()
    ]

    # Stratified sample scan for OCR / encoding / boilerplate artifacts (NEVER extrapolated).
    rng = random.Random(sample_seed)  # noqa: S311 - deterministic audit sampling, non-crypto
    strata_sql = {
        "full_text": "WHERE d.kind = 'judgment' AND NOT d.headnote_only",
        "headnote_with_text": (
            "WHERE d.kind = 'judgment' AND d.headnote_only AND ("
            "NULLIF(BTRIM(coalesce(d.summary, '')), '') IS NOT NULL "
            "OR NULLIF(BTRIM(coalesce(d.raw->>'head_note', '')), '') IS NOT NULL)"
        ),
        "metadata_only_stub": (
            "WHERE d.kind = 'judgment' AND d.headnote_only "
            "AND NULLIF(BTRIM(coalesce(d.summary, '')), '') IS NULL "
            "AND NULLIF(BTRIM(coalesce(d.raw->>'head_note', '')), '') IS NULL"
        ),
    }
    caps = {"full_text": 200, "headnote_with_text": 150, "metadata_only_stub": 150}
    sample_report: dict[str, Any] = {
        "seed": sample_seed,
        "extrapolated_to_full_corpus": False,
        "strata": {},
    }
    for name, where in strata_sql.items():
        rows = list(
            conn.execute(
                text(
                    f"SELECT c.id::text, c.text FROM corpus.chunks c "  # noqa: S608
                    f"JOIN corpus.documents d ON d.id = c.document_id {where} LIMIT 2000"
                )
            ).mappings()
        )
        rng.shuffle(rows)
        picked = rows[: caps[name]]
        n = len(picked)
        replacement_char = sum(1 for r in picked if "\ufffd" in r["text"])
        short_lt_50 = sum(1 for r in picked if len(r["text"].strip()) < 50)
        sample_report["strata"][name] = {
            "sample_n": n,
            "encoding_replacement_char": {
                "count": replacement_char,
                "rate": round(replacement_char / n, 4) if n else None,
                "ci95": _wilson_ci95(replacement_char, n),
            },
            "short_under_50_chars": {
                "count": short_lt_50,
                "rate": round(short_lt_50 / n, 4) if n else None,
                "ci95": _wilson_ci95(short_lt_50, n),
            },
        }

    return {
        "audited_at": datetime.now(UTC).isoformat(),
        "read_only": True,
        "table_counts": table_counts,
        "kind_source_distribution": kind_source,
        "non_judgment_documents": non_judgments,
        "judgment_three_tier_breakdown": tiers,
        "completeness_full_corpus": completeness,
        "chunk_stats_full_corpus": chunk_stats,
        "court_distribution_top25": courts,
        "language_distribution": languages,
        "judgment_year_distribution_top40": years,
        "stratified_sample_quality": sample_report,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Read-only PostgreSQL corpus audit (Runtime 2)")
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args(argv)
    engine = create_engine(DatabaseSettings().sqlalchemy_url)
    try:
        with engine.connect() as conn:
            report = run_audit(conn, sample_seed=args.seed)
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
