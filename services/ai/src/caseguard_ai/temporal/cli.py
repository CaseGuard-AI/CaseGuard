"""Load curated section histories, or ask which text was in force on a date (#275, PRD §10).

    uv run python -m caseguard_ai.temporal.cli load [FILE ...] [--check]
    uv run python -m caseguard_ai.temporal.cli as-of ACT SECTION YYYY-MM-DD
    pnpm temporal:load [-- FILE ...]        pnpm temporal:as-of -- CrPC 497 2015-06-01

``load`` reads the given curation files (default: every ``*.yaml`` in ``services/ai/temporal/``),
validates all of them, and upserts them in one transaction; ``--check`` validates without a
database. Run ``pnpm ai:graph-build`` afterwards for the amendment edges. The format and how to
check a history: ``docs/engineering/temporal-curation.md``.
"""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

from sqlalchemy import create_engine

from caseguard_ai.config import DatabaseSettings
from caseguard_ai.temporal.curation import Act, CurationError, read
from caseguard_ai.temporal.store import AsOf, as_of, load

DEFAULT_DIR = Path(__file__).resolve().parents[3] / "temporal"  # services/ai/temporal


def _files(paths: list[str]) -> list[Path]:
    if paths:
        return [Path(p) for p in paths]
    return sorted(DEFAULT_DIR.glob("*.yaml")) if DEFAULT_DIR.is_dir() else []


def _read_all(files: list[Path]) -> tuple[list[Act], list[CurationError]]:
    acts: list[Act] = []
    errors: list[CurationError] = []
    for path in files:
        try:
            acts.append(read(path))
        except CurationError as exc:
            errors.append(exc)
        except OSError as exc:
            errors.append(CurationError(str(path), [str(exc)]))
    return acts, errors


def _show_errors(errors: list[CurationError]) -> None:
    for exc in errors:
        print(f"{exc.source}:", file=sys.stderr)
        for problem in exc.problems:
            print(f"  - {problem}", file=sys.stderr)


def _print_as_of(result: AsOf) -> None:
    print(f"{result.status}: {result.message}")
    if result.coverage_from:
        print(f"recorded from: {result.coverage_from}")
    if result.version is not None:
        v = result.version
        label = "current" if v.is_current else "historical"
        print(
            f"version: {v.valid_from} to {v.valid_to or 'now'} ({label}, {v.verification_status})"
        )
        print(f"source: {v.source_url}")
        if v.heading:
            print(f"heading: {v.heading}")
        print(v.text)
    for title, events in (
        ("amended since", result.amendments_since),
        ("undated events", result.undated_events),
    ):
        if events:
            print(f"{title}:")
            for e in events:
                flag = " (needs confirmation)" if e.needs_confirmation else ""
                print(
                    f"  - {e.commencement_date or '?'} {e.change_type} by "
                    f"{e.amending_act_title}{flag}"
                )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    sub = parser.add_subparsers(dest="command", required=True)
    lp = sub.add_parser("load", help="validate and upsert curation files")
    lp.add_argument("files", nargs="*", help=f"curation YAML files (default: {DEFAULT_DIR}/*.yaml)")
    lp.add_argument("--check", action="store_true", help="validate only, no database")
    ap = sub.add_parser("as-of", help="the version of a section in force on a date")
    ap.add_argument("act", help="act code, e.g. CrPC")
    ap.add_argument("section", help="section id, e.g. 497 or O.XXI.r.60")
    ap.add_argument("on", type=date.fromisoformat, help="YYYY-MM-DD")
    args = parser.parse_args([a for a in (sys.argv[1:] if argv is None else argv) if a != "--"])

    if args.command == "load":
        files = _files(args.files)
        if not files:
            print(f"no curation files given and none in {DEFAULT_DIR}")
            return 1
        acts, errors = _read_all(files)
        if errors:
            _show_errors(errors)
            print(f"not loaded: {len(errors)} file(s) with problems", file=sys.stderr)
            return 1
        if args.check:
            sections = sum(len(a.sections) for a in acts)
            print(f"ok: {len(acts)} act(s), {sections} section(s)")
            return 0
        engine = create_engine(DatabaseSettings().sqlalchemy_url)
        try:
            report = load(engine, acts)
        except CurationError as exc:
            _show_errors([exc])
            return 1
        finally:
            engine.dispose()
        print(report.line())
        return 0

    engine = create_engine(DatabaseSettings().sqlalchemy_url)
    try:
        with engine.connect() as conn:
            _print_as_of(as_of(conn, args.act, args.section, args.on))
    finally:
        engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
