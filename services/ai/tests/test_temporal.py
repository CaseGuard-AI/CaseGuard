"""The temporal data layer (#275, PRD §10 option (b), FR-TEMP-1..6, FR-GRAPH-2).

Everything runs against ``tests/fixtures/temporal/fake_act.yaml``, an invented act. No real
statute history is used or implied.
"""

from __future__ import annotations

import copy
import os
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

import pytest
import yaml
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from caseguard_ai.graph.build import build, section_label
from caseguard_ai.ingest.load import load as load_corpus
from caseguard_ai.temporal.cli import main
from caseguard_ai.temporal.curation import CurationError, parse, read
from caseguard_ai.temporal.store import NOT_CURATED_MESSAGE, as_of, load
from tests.test_graph import migrated_engine
from tests.test_load import record

AI_URL = os.environ.get("AI_TEST_DATABASE_URL")
FIXTURE = Path(__file__).parent / "fixtures" / "temporal" / "fake_act.yaml"
TODAY = date(2026, 11, 29)


def fixture_data() -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load(FIXTURE.read_text(encoding="utf-8"))
    return data


# ── the curation format (no database) ──────────────────────────────────────────────────────


def test_the_fixture_parses_with_derived_periods() -> None:
    act = read(FIXTURE)
    assert act.code == "FWA" and "TEST FIXTURE" in act.title
    s3 = act.sections["3"]
    assert [(v.valid_from, v.valid_to, v.is_current) for v in s3] == [
        (date(2001, 7, 1), date(2005, 1, 1), False),
        (date(2005, 1, 1), date(2012, 3, 15), False),
        (date(2012, 3, 15), None, True),
    ]
    assert s3[2].verification_status == "verified"
    assert s3[0].verification_status == "needs_review"  # the file default
    assert [v.is_current for v in act.sections["4A"]] == [False]  # repealed
    assert act.sections["7"] == []  # declared for its event only


def _problems(data: dict[str, Any]) -> list[str]:
    with pytest.raises(CurationError) as info:
        parse(data, "broken.yaml")
    return info.value.problems


def _mutate(path: str, value: Any) -> dict[str, Any]:
    data = copy.deepcopy(fixture_data())
    *parents, last = path.split("/")
    node: Any = data
    for p in parents:
        node = node[int(p)] if isinstance(node, list) else node[p]
    if value is _DROP:
        del node[last if isinstance(node, dict) else int(last)]
    elif isinstance(node, list):
        node[int(last)] = value
    else:
        node[last] = value
    return data


_DROP = object()


@pytest.mark.parametrize(
    ("path", "value", "expected"),
    [
        # out of order
        ("sections/3/versions/1/valid_from", date(2000, 1, 1), "oldest first"),
        # overlap with the next version
        ("sections/3/versions/0/valid_to", date(2006, 1, 1), "overlaps"),
        # a closed last version with no repeal or omission
        ("sections/3/versions/2/valid_to", date(2020, 1, 1), "needs a repeal or omit"),
        # an event about a section that is not declared
        ("events/0/section", "99", "not under sections"),
        # a version made by an event that does not exist
        ("sections/3/versions/1/introduced_by", "nope", "no event in this file"),
        # a version dated differently from the event that made it
        ("sections/3/versions/1/valid_from", date(2005, 2, 1), "differs from the commencement"),
        ("events/0/change", "renumber", "is not one of"),
        ("events/0/source_url", _DROP, "source_url is required"),
        ("events/0/commencement", _DROP, "needs_confirmation must be true"),
        ("events/1/id", "fwa-2005-s3", "duplicate id"),
        ("sections/3/versions/0/text", " ", "text is required"),
        ("verification_status", "blue", "verification_status"),
        ("sections/3/versions/0/colour", "red", "unknown key"),
        ("sections/3/versions/2/last_verified_on", None, None),  # falls back to the file date
    ],
)
def test_bad_curation_is_refused_with_the_reason(
    path: str, value: Any, expected: str | None
) -> None:
    data = _mutate(path, value)
    if expected is None:
        parse(data, "ok.yaml")
        return
    assert any(expected in p for p in _problems(data)), _problems(data)


def test_a_verified_record_needs_a_verification_date() -> None:
    data = _mutate("last_verified_on", _DROP)
    assert any("needs last_verified_on" in p for p in _problems(data))


def test_check_mode_validates_without_a_database(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["load", "--check", str(FIXTURE)]) == 0
    assert "ok: 1 act(s), 3 section(s)" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("act", "section", "label"),
    [
        ("CrPC", "497", "s.497 CrPC"),
        ("Constitution", "199", "Art.199 Constitution"),
        ("CPC", "O.XXI.r.60", "O.XXI.r.60 CPC"),
    ],
)
def test_section_labels_match_the_citation_graph(act: str, section: str, label: str) -> None:
    assert section_label(act, section) == label


# ── the database ───────────────────────────────────────────────────────────────────────────

pytestmark_db = pytest.mark.skipif(not AI_URL, reason="needs AI_TEST_DATABASE_URL (set in CI)")

RESET = (
    "TRUNCATE corpus.amendment_events, corpus.section_versions, corpus.documents, "
    "corpus.corpus_meta, corpus.graph_entities, ai.answer_traces CASCADE"
)


@pytest.fixture
def engine() -> Iterator[Engine]:
    eng = migrated_engine()
    with eng.begin() as conn:
        conn.execute(text(RESET))  # TRUNCATE is not DELETE: the no-delete trigger allows it
    yield eng
    with eng.begin() as conn:
        conn.execute(text(RESET))
    eng.dispose()


def _rows(engine: Engine, sql: str) -> list[Any]:
    with engine.connect() as conn:
        return list(conn.execute(text(sql)))


@pytestmark_db
def test_load_writes_every_version_and_event_and_a_rerun_changes_nothing(engine: Engine) -> None:
    first = load(engine, [read(FIXTURE)])
    assert (first.events_inserted, first.versions_inserted) == (5, 4)
    versions = _rows(
        engine,
        "SELECT section_id, valid_from, valid_to, is_current, recorded_at, provenance "
        "FROM corpus.section_versions ORDER BY section_id, valid_from",
    )
    assert [(r.section_id, r.is_current) for r in versions] == [
        ("3", False),
        ("3", False),
        ("3", True),
        ("4A", False),
    ]
    assert versions[0].provenance == {"file": "fake_act.yaml", "curated_by": "test suite"}
    flagged = _rows(
        engine, "SELECT event_key FROM corpus.amendment_events WHERE needs_confirmation"
    )
    assert [r.event_key for r in flagged] == ["fwa-2020-s7"]

    again = load(engine, [read(FIXTURE)])
    assert again.changed == 0
    after = _rows(
        engine, "SELECT recorded_at FROM corpus.section_versions ORDER BY section_id, valid_from"
    )
    assert [r.recorded_at for r in after] == [r.recorded_at for r in versions]


@pytestmark_db
def test_a_new_amendment_closes_the_current_version_and_keeps_the_old_ones(engine: Engine) -> None:
    load(engine, [read(FIXTURE)])
    data = fixture_data()
    data["sections"]["3"]["versions"].append(
        {"valid_from": date(2020, 1, 1), "introduced_by": "fwa-2020-s3", "text": "3. [FIXTURE v4]"}
    )
    data["events"].append(
        {
            "id": "fwa-2020-s3",
            "section": "3",
            "change": "substitute",
            "amending_act": "Fictional Widgets (Third Amendment) Act 2020 (TEST FIXTURE)",
            "commencement": date(2020, 1, 1),
            "source_url": "https://example.invalid/fwa-2020",
        }
    )
    report = load(engine, [parse(data, "fake_act.yaml")])
    assert (report.versions_inserted, report.versions_updated, report.events_inserted) == (1, 1, 1)
    rows = _rows(
        engine,
        "SELECT valid_to, is_current FROM corpus.section_versions "
        "WHERE section_id = '3' ORDER BY valid_from",
    )
    assert [(r.valid_to, r.is_current) for r in rows][-2:] == [
        (date(2020, 1, 1), False),
        (None, True),
    ]


@pytestmark_db
def test_a_file_that_drops_a_recorded_version_is_refused(engine: Engine) -> None:
    load(engine, [read(FIXTURE)])
    data = fixture_data()
    del data["sections"]["3"]["versions"][0]
    with pytest.raises(CurationError, match="never deleted"):
        load(engine, [parse(data, "fake_act.yaml")])
    assert len(_rows(engine, "SELECT 1 FROM corpus.section_versions")) == 4  # rolled back


@pytestmark_db
def test_versions_cannot_be_deleted(engine: Engine) -> None:
    load(engine, [read(FIXTURE)])
    with pytest.raises(DBAPIError, match="never deleted"), engine.begin() as conn:
        conn.execute(text("DELETE FROM corpus.section_versions WHERE section_id = '3'"))


@pytestmark_db
def test_the_same_act_in_two_files_is_refused(engine: Engine) -> None:
    with pytest.raises(CurationError, match="more than one file"):
        load(engine, [read(FIXTURE), read(FIXTURE)])


# ── as of a date (FR-TEMP-5, FR-TEMP-6) ────────────────────────────────────────────────────


@pytestmark_db
@pytest.mark.parametrize(
    ("on", "marker", "current"),
    [
        (date(2001, 7, 1), "v1", False),
        (date(2004, 12, 31), "v1", False),  # the day before the substitution
        (date(2005, 1, 1), "v2", False),  # the day it commenced
        (date(2012, 3, 14), "v2", False),
        (date(2012, 3, 15), "v3", True),
        (TODAY, "v3", True),
    ],
)
def test_as_of_returns_the_version_in_force_around_each_amendment(
    engine: Engine, on: date, marker: str, current: bool
) -> None:
    load(engine, [read(FIXTURE)])
    with engine.connect() as conn:
        result = as_of(conn, "FWA", "3", on, today=TODAY)
    assert result.status == "in_force" and result.version is not None
    assert f"FIXTURE TEXT {marker}" in result.version.text
    assert result.version.is_current is current and result.historical is not current
    assert result.coverage_from == date(2001, 7, 1)


@pytestmark_db
def test_as_of_lists_the_amendments_between_the_date_and_today(engine: Engine) -> None:
    load(engine, [read(FIXTURE)])
    with engine.connect() as conn:
        old = as_of(conn, "FWA", "3", date(2003, 1, 1), today=TODAY)
        new = as_of(conn, "FWA", "3", date(2013, 1, 1), today=TODAY)
    assert [e.event_key for e in old.amendments_since] == ["fwa-2005-s3", "fwa-2012-s3"]
    assert new.amendments_since == ()
    assert old.version is not None and old.version.valid_to == date(2005, 1, 1)


@pytestmark_db
def test_as_of_says_what_it_does_not_know(engine: Engine) -> None:
    load(engine, [read(FIXTURE)])
    with engine.connect() as conn:
        before = as_of(conn, "FWA", "3", date(1999, 1, 1), today=TODAY)
        repealed = as_of(conn, "FWA", "4A", date(2019, 1, 1), today=TODAY)
        not_curated = as_of(conn, "FWA", "7", date(2019, 1, 1), today=TODAY)
        unknown = as_of(conn, "PPC", "302", date(2019, 1, 1), today=TODAY)
    # Never the current text for a date outside the recorded history (FR-TEMP-6).
    assert before.status == "before_coverage" and before.version is None
    assert "2001-07-01" in before.message
    assert repealed.status == "not_in_force" and repealed.version is None
    assert "2018-06-30" in repealed.message
    assert not_curated.status == unknown.status == "not_curated"
    assert not_curated.message == NOT_CURATED_MESSAGE and not_curated.version is None
    assert [e.event_key for e in not_curated.undated_events] == ["fwa-2020-s7"]


# ── amendment edges (FR-GRAPH-2) ───────────────────────────────────────────────────────────

AMENDMENT_EDGES = (
    "SELECT g.type, s.type AS src_type, s.label AS src, d.label AS dst, g.valid_from, "
    "g.extraction_method, g.confidence, g.human_confirmed, g.provenance_doc_id "
    "FROM corpus.graph_edges g JOIN corpus.graph_entities s ON s.id = g.src_entity "
    "JOIN corpus.graph_entities d ON d.id = g.dst_entity "
    "WHERE g.type IN ('AMENDS', 'SUBSTITUTES', 'INSERTS', 'OMITS', 'REPEALS') ORDER BY 1, 4"
)


@pytestmark_db
def test_the_graph_build_adds_one_edge_per_amendment_event(engine: Engine) -> None:
    load(engine, [read(FIXTURE)])
    build(engine)
    edges = _rows(engine, AMENDMENT_EDGES)
    assert [(e.type, e.dst, e.valid_from) for e in edges] == [
        ("AMENDS", "s.3 FWA", date(2012, 3, 15)),
        ("INSERTS", "s.4A FWA", date(2005, 1, 1)),
        ("OMITS", "s.7 FWA", None),
        ("REPEALS", "s.4A FWA", date(2018, 6, 30)),
        ("SUBSTITUTES", "s.3 FWA", date(2005, 1, 1)),
    ]
    assert {e.src_type for e in edges} == {"amendment_act"}
    by_type = {e.type: e for e in edges}
    assert by_type["SUBSTITUTES"].human_confirmed and by_type["SUBSTITUTES"].confidence == 1.0
    assert by_type["OMITS"].confidence == 0.5  # needs confirmation
    assert by_type["AMENDS"].extraction_method == "human"

    report = build(engine)  # idempotent
    assert (report.inserted, report.updated, report.removed) == (0, 0, 0)


@pytestmark_db
def test_amendment_edges_follow_the_events(engine: Engine) -> None:
    load_corpus(
        engine,
        [
            record(
                id="pakistan_code-fwa2005",
                title="Fictional Widgets (Amendment) Act 2005 (TEST FIXTURE)",
                source_url="https://example.invalid/fictional-widgets-amendment-act-2005",
                full_text="1. Short title. This fictional act is a test fixture.\n",
                content_hash="h-fwa2005",
            )
        ],
        "p@1",
    )
    load(engine, [read(FIXTURE)])
    build(engine)
    edges = {e.type: e for e in _rows(engine, AMENDMENT_EDGES)}
    assert edges["SUBSTITUTES"].provenance_doc_id is not None  # the amending act is in the corpus
    assert edges["AMENDS"].provenance_doc_id is None

    data = fixture_data()
    data["events"] = [e for e in data["events"] if e["id"] != "fwa-2020-s7"]
    del data["sections"]["7"]
    report = load(engine, [parse(data, "fake_act.yaml")])
    assert report.events_removed == 1
    build(engine)
    assert "OMITS" not in {e.type for e in _rows(engine, AMENDMENT_EDGES)}
