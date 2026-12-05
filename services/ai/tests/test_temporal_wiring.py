"""Temporal wiring: as-of answers and the coverage block (#283, FR-TEMP-5/6, FR-RES-11, §10.4).

The corpus is the invented act of ``tests/fixtures/temporal/fake_act.yaml`` (not law), loaded as
a statute document with its *current* text, and its curated history loaded beside it. The
route runs end to end with the fakes of ``test_answer`` (gateway, hash embedder, overlap
reranker, recording support checker).
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, text

from caseguard_ai.ingest.embed import run
from caseguard_ai.ingest.embedder import HashEmbedder
from caseguard_ai.ingest.load import load as load_corpus
from caseguard_ai.research.answer import as_of_text
from caseguard_ai.research.parse import parse_reply
from caseguard_ai.research.prompts import answer_v2
from caseguard_ai.research.store import NewCitation
from caseguard_ai.retrieval.hybrid import Passage, Retrieval
from caseguard_ai.temporal.curation import read
from caseguard_ai.temporal.lookup import Coverage, coverage_for
from caseguard_ai.temporal.store import NOT_CURATED_MESSAGE, AsOf, VersionRecord
from caseguard_ai.temporal.store import load as load_history
from caseguard_ai.trust import verify
from caseguard_ai.trust.support import StubSupportChecker
from tests.test_answer import AI_URL, _rows, conforms, get, p
from tests.test_answer import ask as ask  # noqa: F401  (fixture)
from tests.test_graph import migrated_engine
from tests.test_load import judgment, record

FIXTURE = Path(__file__).parent / "fixtures" / "temporal" / "fake_act.yaml"
TITLE = "Fictional Widgets Act 2001 (TEST FIXTURE)"
# The act's current text, as a consolidated PDF would print it (invented, not law).
CURRENT = (
    "WHEREAS it is expedient to regulate fictional widgets; It is hereby enacted as follows:__\n"
    "3. Licence to sell widgets (fictional). No person shall sell or hire out a widget without "
    "a licence from the Widget Board. [FIXTURE TEXT v3]\n"
    "4. Fees (fictional). The Widget Board may charge a fee for a licence.\n"
    "4A. Widget registers (fictional). [Omitted by the Fictional Widgets (Repeal) Act 2018.]\n"
    "5. Appeals (fictional). An appeal lies to the Widget Tribunal.\n"
    "7. Inspections (fictional). An inspector may enter any widget shop. [CURRENT TEXT ONLY]\n"
)
QUESTION = "Who needs a licence to sell a widget?"
RESET = (
    "TRUNCATE corpus.amendment_events, corpus.section_versions, corpus.documents, "
    "corpus.corpus_meta, ai.answer_traces CASCADE"
)

db = pytest.mark.skipif(not AI_URL, reason="needs AI_TEST_DATABASE_URL (set in CI)")


@contextmanager
def fake_act_engine() -> Iterator[Engine]:
    """The fake act, its history and one judgment (decided 2024-05-02); test_drafting uses it
    too."""
    eng = migrated_engine()
    with eng.begin() as conn:
        conn.execute(text(RESET))  # TRUNCATE is not DELETE: the no-delete trigger allows it
    load_corpus(
        eng,
        [
            record(
                id="pakistan_code-fwa",
                title=TITLE,
                source_url="https://example.invalid/fictional-widgets-act-2001",
                full_text=CURRENT,
                content_hash="h-fwa",
            ),
            judgment(7, full_text="Widget licence refused. A widget seller needs a licence."),
        ],
        "p@1",
    )
    run(eng, HashEmbedder())
    with eng.begin() as conn:
        conn.execute(text("UPDATE corpus.documents SET retrieved_at = now()"))
    load_history(eng, [read(FIXTURE)])
    try:
        yield eng
    finally:
        with eng.begin() as conn:
            conn.execute(text(RESET))
        eng.dispose()


@pytest.fixture
def engine() -> Iterator[Engine]:
    """Overrides ``test_answer.engine`` for the ``ask`` fixture."""
    with fake_act_engine() as eng:
        yield eng


def _n(message: str, section: str) -> int:
    """The prompt's number for the fake act's ``section`` (its heading ends "s. 4A", or goes
    on with the version note)."""
    for n, line in re.findall(r"^\[p:(\d+)\] (.*)$", message, re.M):
        if re.search(rf"— s\. {re.escape(section)}(?: \(|$)", line):
            return int(n)
    raise AssertionError(f"s. {section} was not among the passages")


def cites(section: str, quote: str) -> Any:
    def reply(msg: str) -> str:
        n = _n(msg, section)
        return f'ANSWER:\nThe Act says so [[p:{n}]].\nQUOTES:\n[p:{n}] "{quote}"'

    return reply


def _shown(ask: Any, section: str) -> str:
    """The text of ``section``'s passage in the last prompt the model saw."""
    message: str = ask.gateways[-1].calls[-1][-1]["content"]
    n = _n(message, section)
    start = message.index(f"[p:{n}]")
    end = message.find("\n[p:", start + 1)
    return message[start : end if end != -1 else None]


def _one(body: dict[str, Any]) -> dict[str, Any]:
    conforms("Answer", body)
    assert body["answerable"] is True, body
    (citation,) = body["citations"]
    return citation  # type: ignore[no-any-return]


# ── dates around each amendment (FR-TEMP-5) ────────────────────────────────────────────────

V1 = "No person shall sell a widget without a licence. [FIXTURE TEXT v1]"
V2 = "No person shall sell or hire out a widget without a licence. [FIXTURE TEXT v2]"
V3 = "without a licence from the Widget Board. [FIXTURE TEXT v3]"


@db
@pytest.mark.parametrize(
    ("on", "quote", "valid", "since"),
    [
        ("2001-07-01", V1, ("2001-07-01", "2005-01-01"), ["substitute", "amend"]),
        ("2004-12-31", V1, ("2001-07-01", "2005-01-01"), ["substitute", "amend"]),
        ("2005-01-01", V2, ("2005-01-01", "2012-03-15"), ["amend"]),
        ("2012-03-14", V2, ("2005-01-01", "2012-03-15"), ["amend"]),
    ],
)
def test_a_historical_date_quotes_and_checks_the_version_in_force(
    ask: Any, on: str, quote: str, valid: tuple[str, str], since: list[str]
) -> None:
    citation = _one(ask(cites("3", quote), question=QUESTION, lawAsOf=on).json())
    # The model was shown the version, and the quote is verbatim from it (FR-RES-10).
    assert quote in _shown(ask, "3") and "FIXTURE TEXT v3" not in _shown(ask, "3")
    assert f"text in force on {on}" in _shown(ask, "3")
    assert citation["quote"] == quote
    assert citation["verification"]["checks"]["existence"] == "pass"
    assert citation["verification"]["checks"]["currency"] == "historical"
    assert "amended_since" in citation["verification"]["flags"]
    assert "temporal" not in citation["verification"]["checks"]
    t = citation["temporal"]
    assert (t["status"], t["curated"], t["historical"], t["asOf"]) == ("in_force", True, True, on)
    assert (t["validFrom"], t["validTo"]) == valid
    assert t["coverageFrom"] == "2001-07-01"
    assert [a["changeType"] for a in t["amendmentsSince"]] == since
    assert all(a["sourceUrl"].startswith("https://example.invalid/") for a in t["amendmentsSince"])


@db
@pytest.mark.parametrize("on", ["2012-03-15", "2020-01-01"])
def test_a_date_after_the_last_amendment_keeps_the_current_text(ask: Any, on: str) -> None:
    citation = _one(ask(cites("3", V3), question=QUESTION, lawAsOf=on).json())
    assert "FIXTURE TEXT v3" in _shown(ask, "3") and "text in force on" not in _shown(ask, "3")
    t = citation["temporal"]
    assert (t["status"], t["historical"], t["validFrom"]) == ("in_force", False, "2012-03-15")
    assert "validTo" not in t and t["amendmentsSince"] == []
    assert citation["verification"]["checks"]["currency"] == "current"
    assert "amended_since" not in citation["verification"]["flags"]


@db
def test_quoting_the_current_text_on_a_historical_date_fails_existence(ask: Any) -> None:
    # The model only ever sees the 2003 text, so a quote of today's text cannot be verified.
    citation = _one(ask(cites("3", V3), question=QUESTION, lawAsOf="2003-01-01").json())
    assert citation["verification"]["status"] == "unverified"
    assert citation["temporal"]["historical"] is True


@db
def test_an_inserted_then_repealed_section_on_a_date_it_was_in_force(ask: Any) -> None:
    quote = "Every licensee shall keep a register of widgets."
    citation = _one(ask(cites("4A", quote), question=QUESTION, lawAsOf="2010-06-01").json())
    assert quote in _shown(ask, "4A") and "Omitted" not in _shown(ask, "4A")
    t = citation["temporal"]
    assert (t["status"], t["historical"]) == ("in_force", True)
    assert (t["validFrom"], t["validTo"]) == ("2005-01-01", "2018-06-30")
    assert [a["changeType"] for a in t["amendmentsSince"]] == ["repeal"]


# ── what it does not know (FR-TEMP-6) ──────────────────────────────────────────────────────


@db
def test_a_date_before_the_recorded_history_is_honest(ask: Any) -> None:
    citation = _one(ask(cites("3", V3), question=QUESTION, lawAsOf="1999-01-01").json())
    assert "FIXTURE TEXT v3" in _shown(ask, "3")  # the current text, never called historical
    t = citation["temporal"]
    assert (t["status"], t["curated"], t["historical"]) == ("before_coverage", True, False)
    assert "validFrom" not in t and t["coverageFrom"] == "2001-07-01"
    assert "2001-07-01" in t["message"]
    assert citation["verification"]["checks"]["currency"] == "unknown"


@db
def test_a_repealed_section_after_its_repeal_is_honest(ask: Any) -> None:
    citation = _one(
        ask(cites("4A", "Omitted by the Fictional Widgets"), lawAsOf="2019-01-01").json()
    )
    assert "Omitted" in _shown(ask, "4A")
    t = citation["temporal"]
    assert (t["status"], t["curated"], t["historical"]) == ("not_in_force", True, False)
    assert "2018-06-30" in t["message"] and "validFrom" not in t
    # Not in force on the date: the blocking repealed flag (PRD §7 step 3, #296).
    assert "repealed" in citation["verification"]["flags"]
    assert citation["verification"]["status"] == "needs_review"


@db
def test_a_section_with_no_curated_versions_is_current_text_only(ask: Any) -> None:
    citation = _one(
        ask(cites("7", "An inspector may enter any widget shop"), lawAsOf="2019-01-01").json()
    )
    t = citation["temporal"]
    assert (t["status"], t["curated"], t["historical"]) == ("not_curated", False, False)
    assert t["message"] == NOT_CURATED_MESSAGE and t["amendmentsSince"] == []
    assert citation["verification"]["checks"]["currency"] == "unknown"


# ── without a date ─────────────────────────────────────────────────────────────────────────


@db
def test_without_a_date_only_the_curated_flag_is_new(ask: Any, engine: Engine) -> None:
    def reply(msg: str) -> str:
        s3, j = _n(msg, "3"), p(msg, "VS The State")
        return (
            f"ANSWER:\nA licence is needed [[p:{s3}]]. It was refused [[p:{j}]].\nQUOTES:\n"
            f'[p:{s3}] "{V3}"\n[p:{j}] "A widget seller needs a licence."'
        )

    body = ask(reply, question=QUESTION).json()
    conforms("Answer", body)
    assert "asOfNote" not in body
    statute, case = body["citations"]
    t = statute["temporal"]
    assert (t["status"], t["curated"], t["historical"]) == ("in_force", True, False)
    assert "asOf" not in t and t["amendmentsSince"] == []
    assert "amended_since" not in statute["verification"]["flags"]
    assert "temporal" not in case  # judgments carry nothing
    assert case["verification"]["checks"]["currency"] == "unknown"
    # The trace keeps the lookups (no text), and nothing else in it changed.
    (trace,) = _rows(
        engine, "SELECT models FROM ai.answer_traces WHERE request_id = :r", r=body["requestId"]
    )
    assert set(trace.models) == {
        "embedding",
        "reranker",
        "prompt",
        "verifier",
        "support",
        "generation",
        "invalid_markers",
        "temporal",
        "rewrite_prompt",  # #303: the rewrite is on; the fake's empty one adds no query
        "rewrite_model",
    }
    lookups = {e["section"]: e for e in trace.models["temporal"]}
    assert lookups["3"]["status"] == "in_force" and lookups["3"]["act"] == "FWA"
    assert lookups["7"]["status"] == "not_curated" and "text" not in lookups["3"]
    # The citation route reads the same stored block (FR-TRUST-10).
    fetched = get(ask, f"/ai/v1/citations/{statute['id']}").json()
    conforms("Citation", fetched)
    assert fetched["temporal"] == t


# ── the Urdu path (answer-v2) ──────────────────────────────────────────────────────────────


@db
def test_a_roman_urdu_question_on_a_date_quotes_the_version_too(ask: Any) -> None:
    def reply(msg: str) -> str:
        if msg.startswith("Question (Roman Urdu)"):
            return QUESTION
        n = _n(msg, "3")
        return (
            f"ANSWER:\nWidget bechne ke liye licence zaroori hai [[p:{n}]].\n"
            f'QUOTES:\n[p:{n}] "{V1}"\nENGLISH CLAIMS:\n[p:{n}] A licence is needed.\n'
        )

    body = ask(
        reply, question="Widget bechne ke liye licence kis ko chahiye hai?", lawAsOf="2003-01-01"
    ).json()
    citation = _one(body)
    assert body["language"] == "roman_ur"
    assert ask.gateways[-1].calls[-1][0]["content"] == answer_v2.SYSTEM
    assert citation["quote"] == V1
    assert citation["verification"]["checks"]["existence"] == "pass"
    assert citation["temporal"]["historical"] is True


# ── units (no database) ────────────────────────────────────────────────────────────────────


def _passage(section: str, chunk: int, kind: str | None = "statute") -> Passage:
    return Passage(
        origin="corpus",
        chunk_id=uuid.UUID(int=chunk),
        document_id=uuid.UUID(int=99),
        text=f"current text of {section}, chunk {chunk}",
        locator=f"s. {section}",
        section_id=section,
        headnote_only=False,
        third_party=False,
        title=TITLE,
        kind=kind,
    )


def _historical(section: str) -> Coverage:
    version = VersionRecord(
        heading=None,
        text=f"old text of {section}",
        valid_from=date(2001, 1, 1),
        valid_to=date(2005, 1, 1),
        is_current=False,
        recorded_at=None,
        verification_status="needs_review",
        last_verified_on=None,
        source_url="https://example.invalid/",
    )
    as_of = AsOf("in_force", "FWA", section, date(2003, 1, 1), "m", version=version)
    return Coverage(as_of, date(2003, 1, 1))


def test_a_section_split_over_two_chunks_is_shown_once_as_its_version() -> None:
    a, b, other = _passage("3", 1), _passage("3", 2), _passage("5", 3)
    coverage = {a.chunk_id: _historical("3"), b.chunk_id: _historical("3")}
    out = as_of_text(Retrieval(passages=[a, b, other]), coverage)
    assert [x.text for x in out.passages] == ["old text of 3", other.text]


def test_nothing_changes_without_a_historical_version() -> None:
    found = Retrieval(passages=[_passage("3", 1)])
    assert as_of_text(found, {}) is found


class _NoQueries:
    def execute(self, *_: Any, **__: Any) -> Any:
        raise AssertionError("no statute passage, so no query")


def test_judgments_and_case_passages_need_no_lookup() -> None:
    passages = [_passage("3", 1, kind="judgment"), _passage("3", 2, kind=None)]
    assert coverage_for(_NoQueries(), passages, date(2003, 1, 1)) == {}  # type: ignore[arg-type]


def test_amendments_since_add_the_flag_and_the_block_is_stored_in_checks() -> None:
    passage = _passage("3", 1)
    passage = Passage(**{**passage.__dict__, "text": "No person shall sell a widget at all."})

    class _Conn:
        def execute(self, *_: Any, **__: Any) -> Any:
            class _R:
                def first(self) -> Any:
                    return (1,)

            return _R()

    block = {"status": "in_force", "historical": True, "amendmentsSince": [{"changeType": "amend"}]}
    reply = parse_reply('ANSWER:\nYes [[p:1]].\nQUOTES:\n[p:1] "No person shall sell a widget"')
    verified = verify.verify_markers(
        _Conn(),  # type: ignore[arg-type]
        reply,
        {1: passage},
        support_checker=StubSupportChecker(),
        allowed_providers=None,
        languages={},
        now=datetime.now(UTC),
        stale_days=None,
        temporal={passage.chunk_id: block},
    )
    (c,) = verified.citations
    assert "amended_since" in c.flags and c.checks["currency"] == "historical"
    assert c.checks["temporal"] == block
    # The flag is non-blocking: support alone decides between verified and needs_review.
    assert c.status in ("verified", "needs_review")


def _verify_with(block: dict[str, Any]) -> NewCitation:
    passage = _passage("4A", 1)

    class _Conn:
        def execute(self, *_: Any, **__: Any) -> Any:
            class _R:
                def first(self) -> Any:
                    return (1,)

            return _R()

    reply = parse_reply('ANSWER:\nCurrent text of 4A [[p:1]].\nQUOTES:\n[p:1] "current text of 4A"')
    verified = verify.verify_markers(
        _Conn(),  # type: ignore[arg-type]
        reply,
        {1: passage},
        support_checker=StubSupportChecker(),
        allowed_providers=None,
        languages={},
        now=datetime.now(UTC),
        stale_days=None,
        temporal={passage.chunk_id: block},
    )
    (c,) = verified.citations
    return c


def test_a_section_not_in_force_on_the_date_is_flagged_repealed() -> None:
    c = _verify_with({"status": "not_in_force", "historical": False, "amendmentsSince": []})
    assert c.checks["support"] == "pass"  # the flag alone blocks it
    assert "repealed" in c.flags and c.status == "needs_review"
    assert c.checks["currency"] == "unknown"


@pytest.mark.parametrize("status", ["before_coverage", "not_curated", "in_force"])
def test_other_statuses_raise_no_repealed_flag(status: str) -> None:
    c = _verify_with({"status": status, "historical": False, "amendmentsSince": []})
    assert "repealed" not in c.flags
