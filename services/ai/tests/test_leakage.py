"""SEC-8 (PRD §9): marker leakage tests for the graph, precedents, ask, drafting and ingestion.

User A's case holds a chunk with a word no public document contains (``MARKER``), a marker
law-report citation and a marker section reference. Nothing user B can reach (and nothing the
public graph or precedent search shows) may ever contain any of them. Each scope test has a
positive control: user A, asking within their own case, does see the marker, so a pass is
never just a fixture that finds nothing. A failure here blocks release.
"""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from caseguard_ai.api import deps
from caseguard_ai.config import get_document_settings, get_settings
from caseguard_ai.graph.build import build
from caseguard_ai.graph.citations import find_citations, find_sections
from caseguard_ai.ingest import ingestion
from caseguard_ai.ingest.embed import run
from caseguard_ai.ingest.embedder import HashEmbedder
from caseguard_ai.ingest.load import load
from caseguard_ai.main import app
from caseguard_ai.precedents import search as search_module
from caseguard_ai.retrieval.hybrid import Scope, retrieve
from caseguard_ai.retrieval.reranker import OverlapReranker
from tests.conftest import TOKEN
from tests.test_answer import AI_URL, PPC, FakeGateway, RecordingSupport, conforms, p
from tests.test_graph import corpus, migrated_engine
from tests.test_ingestion import PARAGRAPHS, body, make_pdf, no_ocr  # noqa: F401  (a fixture)
from tests.test_load import record
from tests.test_retrieval import MARKER

pytestmark = pytest.mark.skipif(not AI_URL, reason="needs AI_TEST_DATABASE_URL (set in CI)")

AUTH = {"Authorization": f"Bearer {TOKEN}"}
MARKER_CITATION = "2099 SCMR 4242"  # a law report from a year no judgment is from
MARKER_SECTION = "section 4099 Cr.P.C."  # a section the CrPC does not have
MARKER_SECTION_LABEL = "s.4099 CrPC"
# Everything that would show that user A's case reached the output. None of them can occur
# inside a UUID (a bare "4099" would: it is hex), so a match is never a coincidence.
MARKERS = (MARKER, MARKER_CITATION, "2099 SCMR", MARKER_SECTION_LABEL, "s.4099", "section 4099")

USER_A, USER_B = uuid.uuid4(), uuid.uuid4()
CASE_A, CASE_B = uuid.uuid4(), uuid.uuid4()
DOC_A = uuid.uuid4()

# Shares words with the research question, the drafting query and the precedent query, so it
# is a strong candidate wherever the scope lets it in.
CASE_TEXT = (
    f"Client statement {MARKER}: the punishment of qatl-i-amd, bail application grounds for "
    f"bail s.302 PPC, zephyr quarantine bail. Counsel relied on {MARKER_CITATION} and on bail "
    f"under {MARKER_SECTION} {MARKER}."
)

RESET = (
    "TRUNCATE corpus.documents, corpus.corpus_meta, corpus.graph_entities, ai.answer_traces,"
    " ai.case_chunks, ai.ingestions CASCADE"
)


def leaked(value: Any) -> list[str]:
    """The markers found anywhere in ``value`` (a str, or anything JSON-serialisable)."""
    s = value if isinstance(value, str) else json.dumps(value, default=str)
    return [m for m in MARKERS if m in s]


def scope(user: uuid.UUID, *cases: uuid.UUID) -> dict[str, Any]:
    return {
        "userId": str(user),
        "accountId": str(uuid.uuid4()),
        "allowedCaseIds": [str(c) for c in cases],
    }


def _case_chunk(engine: Engine, user: uuid.UUID, case: uuid.UUID, document: uuid.UUID) -> None:
    (vector,) = HashEmbedder().embed([CASE_TEXT])
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO ai.case_chunks (user_id, case_id, document_id, ordinal, locator,"
                " text, token_count, chunker_version, embedding)"
                " VALUES (:u, :c, :d, 0, 'p. 1', :t, 60, '1', CAST(:v AS vector))"
            ),
            {"u": user, "c": case, "d": document, "t": CASE_TEXT, "v": str(vector)},
        )


@pytest.fixture
def engine() -> Iterator[Engine]:
    """test_graph's corpus plus the PPC, embedded, with user A's marker chunk and the graph."""
    eng = migrated_engine()
    with eng.begin() as conn:
        conn.execute(text(RESET))
    load(eng, [*corpus(), record(full_text=PPC, content_hash="h-ppc")], "p@1")
    run(eng, HashEmbedder())
    with eng.begin() as conn:  # freshly retrieved, so nothing is "stale" by the calendar
        conn.execute(text("UPDATE corpus.documents SET retrieved_at = now()"))
    _case_chunk(eng, USER_A, CASE_A, DOC_A)
    # A's chunk under B's case id too: scope is user AND case, so B's own case must not bring it.
    _case_chunk(eng, USER_A, CASE_B, uuid.uuid4())
    build(eng)
    yield eng
    with eng.begin() as conn:
        conn.execute(text(RESET))
    eng.dispose()


@pytest.fixture
def client(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("AI_SERVICE_TOKEN", TOKEN)
    get_settings.cache_clear()
    app.dependency_overrides[deps.get_engine] = lambda: engine
    app.dependency_overrides[deps.get_embedder] = HashEmbedder
    app.dependency_overrides[deps.get_reranker] = OverlapReranker
    app.dependency_overrides[deps.get_support_checker] = RecordingSupport
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
    get_settings.cache_clear()


def test_the_marker_is_a_citation_and_a_section_the_graph_would_take() -> None:
    """The control for the graph tests: in a judgment, this text would make graph facts."""
    assert MARKER_CITATION in find_citations(CASE_TEXT)
    assert MARKER_SECTION_LABEL in [s.label for s in find_sections(CASE_TEXT)]


# ── the graph build ────────────────────────────────────────────────────────────────────────


def _graph_rows(engine: Engine) -> list[str]:
    with engine.connect() as conn:
        return [
            *conn.execute(
                text("SELECT row_to_json(e)::text FROM corpus.graph_entities e")
            ).scalars(),
            *conn.execute(text("SELECT row_to_json(g)::text FROM corpus.graph_edges g")).scalars(),
        ]


def test_the_graph_takes_no_entity_or_edge_from_case_data(engine: Engine) -> None:
    rows = _graph_rows(engine)
    assert rows  # the public corpus did make a graph
    assert [r for r in rows if leaked(r)] == []
    with engine.connect() as conn:
        case_ids = {
            str(i)
            for r in conn.execute(text("SELECT id, document_id FROM ai.case_chunks"))
            for i in r
        }
    assert not [r for r in rows if any(i in r for i in case_ids)]


def test_a_rebuild_still_takes_nothing_from_case_data(engine: Engine) -> None:
    _case_chunk(engine, USER_B, CASE_B, uuid.uuid4())
    report = build(engine)
    assert (report.inserted, report.removed) == (0, 0)
    assert [r for r in _graph_rows(engine) if leaked(r)] == []


# ── precedents ─────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "query",
    [f"{MARKER} zephyr quarantine bail", MARKER_CITATION, f"{MARKER_SECTION} bail {MARKER}"],
)
def test_precedent_search_and_relationships_never_return_case_content(
    client: TestClient, query: str
) -> None:
    body_ = {"requestId": str(uuid.uuid4()), "query": query, "limit": 50}
    r = client.post("/ai/v1/precedents/search", json=body_, headers=AUTH)
    assert r.status_code == 200, r.text
    conforms("PrecedentSearchResult", r.json())
    hits = r.json()["hits"]
    assert hits  # the public judgments still come back
    assert leaked(r.json()) == []
    assert str(DOC_A) not in r.text
    for hit in hits:
        rel = client.get(f"/ai/v1/precedents/{hit['sourceId']}/relationships", headers=AUTH)
        assert rel.status_code == 200, rel.text
        assert leaked(rel.json()) == []


def test_a_section_filter_with_the_marker_section_finds_nothing(client: TestClient) -> None:
    body_ = {
        "requestId": str(uuid.uuid4()),
        "query": "bail",
        "filters": {"sectionRef": MARKER_SECTION},
    }
    r = client.post("/ai/v1/precedents/search", json=body_, headers=AUTH)
    assert r.status_code == 200, r.text
    assert r.json()["hits"] == []


def test_precedent_search_never_searches_a_case(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Precedent search passes retrieval a scope with no cases, so ai.case_chunks never
    contributes. This fails if search ever widens that scope or keeps a case passage."""
    seen: list[tuple[Scope, list[str]]] = []

    def spy(conn: Any, question: str, scope_: Scope, *args: Any, **kw: Any) -> Any:
        found = retrieve(conn, question, scope_, *args, **kw)
        seen.append((scope_, [e["origin"] for e in found.dense + found.sparse]))
        return found

    monkeypatch.setattr(search_module, "retrieve", spy)
    body_ = {"requestId": str(uuid.uuid4()), "query": f"{MARKER} zephyr quarantine bail"}
    r = client.post("/ai/v1/precedents/search", json=body_, headers=AUTH)
    assert r.status_code == 200, r.text
    assert seen  # the spy did see the search
    for scope_, origins in seen:
        assert scope_.allowed_case_ids == ()
        assert origins and set(origins) == {"corpus"}


def test_a_case_document_has_no_relationships(client: TestClient) -> None:
    r = client.get(f"/ai/v1/precedents/{DOC_A}/relationships", headers=AUTH)
    assert r.status_code == 404
    assert leaked(r.text) == []


# ── ask and drafting ───────────────────────────────────────────────────────────────────────


def exfiltrate(msg: str) -> str:
    """A model that tries to leak: it cites every passage it was shown, quotes the marker from
    any passage that holds it, and repeats the marker in its answer."""
    blocks = re.split(r"^\[p:(\d+)\] ", msg, flags=re.M)[1:]
    shown = {int(n): block for n, block in zip(blocks[::2], blocks[1::2], strict=True)}
    n302 = p(msg, "s. 302")
    lines = [f"Qatl-i-amd is punished with death as qisas [[p:{n302}]]."]
    quotes = [f'[p:{n302}] "be punished with death as qisas"']
    for n, block in shown.items():
        if MARKER in block:
            lines.append(f"The client's statement says {MARKER} [[p:{n}]].")
            quotes.append(f'[p:{n}] "{MARKER}"')
    return "ANSWER:\n" + "\n".join(lines) + "\nQUOTES:\n" + "\n".join(quotes)


def _gateway() -> FakeGateway:
    gateway = FakeGateway(exfiltrate)
    app.dependency_overrides[deps.get_gateway] = lambda: gateway
    return gateway


def ask(client: TestClient, scope_: dict[str, Any]) -> tuple[Any, FakeGateway]:
    gateway = _gateway()
    r = client.post(
        "/ai/v1/research/answer",
        json={
            "requestId": str(uuid.uuid4()),
            "question": "What is the punishment of qatl-i-amd?",
            "scope": scope_,
            "allowedProviders": ["ollama"],
        },
        headers=AUTH,
    )
    assert r.status_code == 200, r.text
    conforms("Answer", r.json())
    return r.json(), gateway


def draft(client: TestClient, scope_: dict[str, Any]) -> tuple[Any, FakeGateway]:
    gateway = _gateway()
    r = client.post(
        "/ai/v1/drafting/sections",
        json={
            "requestId": str(uuid.uuid4()),
            "templateId": "bail_application",
            "sectionKey": "grounds",
            "fields": {"offences": "s.302 PPC"},
            "otherSections": [],
            "scope": scope_,
            "allowedProviders": ["ollama"],
        },
        headers=AUTH,
    )
    assert r.status_code == 200, r.text
    conforms("DraftSectionResult", r.json())
    return r.json(), gateway


ROUTES = {"ask": ask, "draft": draft}


@pytest.mark.parametrize("route", ROUTES)
def test_the_owner_sees_their_own_marker(client: TestClient, route: str) -> None:
    """The positive control: within A's own case, the marker reaches the model and the answer."""
    out, gateway = ROUTES[route](client, scope(USER_A, CASE_A))
    assert MARKER in gateway.calls[0][-1]["content"]
    assert MARKER in out["text"]
    assert any(c["sourceId"] == str(DOC_A) for c in out["citations"])


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize(
    "allowed",
    [(), (CASE_B,), (CASE_A,), (CASE_B, CASE_A)],
    ids=["no-case", "own-case", "a-case-id", "own-and-a-case-id"],
)
def test_another_user_never_gets_the_marker(
    client: TestClient, route: str, allowed: tuple[uuid.UUID, ...]
) -> None:
    out, gateway = ROUTES[route](client, scope(USER_B, *allowed))
    (messages,) = gateway.calls
    assert leaked(messages) == []
    assert leaked(out) == []
    assert all(c["sourceId"] != str(DOC_A) for c in out["citations"])
    for c in out["citations"]:
        got = client.get(f"/ai/v1/citations/{c['id']}", headers=AUTH)
        assert leaked(got.json()) == []


@pytest.mark.parametrize("route", ROUTES)
def test_the_stored_trace_of_another_users_request_holds_no_case_chunk(
    client: TestClient, engine: Engine, route: str
) -> None:
    out, _ = ROUTES[route](client, scope(USER_B, CASE_A))
    with engine.connect() as conn:
        chunk_ids = [str(i) for i in conn.execute(text("SELECT id FROM ai.case_chunks")).scalars()]
        trace = conn.execute(
            text("SELECT row_to_json(t)::text FROM ai.answer_traces t WHERE request_id = :r"),
            {"r": out["requestId"]},
        ).scalar_one()
    assert leaked(trace) == []
    assert not [i for i in chunk_ids if i in trace]


def test_a_case_document_is_never_served_as_a_source(client: TestClient) -> None:
    out, _ = ask(client, scope(USER_A, CASE_A))
    (case_citation,) = [c for c in out["citations"] if c["sourceId"] == str(DOC_A)]
    r = client.get(f"/ai/v1/sources/{case_citation['sourceId']}", headers=AUTH)
    assert r.status_code == 404
    assert leaked(r.text) == []


# ── ingestion ──────────────────────────────────────────────────────────────────────────────


@pytest.fixture
def uploads(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    monkeypatch.setenv("UPLOADS_DIR", str(tmp_path))
    get_document_settings.cache_clear()
    yield tmp_path
    get_document_settings.cache_clear()


@pytest.fixture
def submit(client: TestClient, uploads: Path, no_ocr: None) -> Callable[..., tuple[uuid.UUID, Any]]:  # noqa: F811
    """Write a PDF for (user, case) into the blob store and submit it for ingestion."""

    def _submit(user: uuid.UUID, case: uuid.UUID, paragraphs: list[str]) -> tuple[uuid.UUID, Any]:
        document, payload = body(user=user, case=case)
        path = ingestion.blob_path(uploads, payload["storageKey"])
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(make_pdf(["\n\n".join(paragraphs)]))
        r = client.post(f"/ai/v1/documents/{document}/ingestion", json=payload, headers=AUTH)
        return document, r

    return _submit


def _rows_of(engine: Engine, document: uuid.UUID) -> list[Any]:
    with engine.connect() as conn:
        return list(
            conn.execute(
                text("SELECT user_id, case_id, text FROM ai.case_chunks WHERE document_id = :d"),
                {"d": document},
            )
        )


def _run_queue(engine: Engine) -> int:
    return ingestion.run_queue(engine, HashEmbedder, get_document_settings())


MARKED = [*PARAGRAPHS, f"The confidential instruction of the client is {MARKER} on bail."]


def test_ingestion_writes_chunks_with_only_the_callers_user_and_case(
    engine: Engine, submit: Callable[..., Any]
) -> None:
    doc_a, ra = submit(USER_A, CASE_A, MARKED)
    doc_b, rb = submit(USER_B, CASE_B, PARAGRAPHS)
    assert (ra.status_code, rb.status_code) == (202, 202)
    assert _run_queue(engine) == 2
    rows_a, rows_b = _rows_of(engine, doc_a), _rows_of(engine, doc_b)
    assert rows_a and rows_b
    assert {(r.user_id, r.case_id) for r in rows_a} == {(USER_A, CASE_A)}
    assert {(r.user_id, r.case_id) for r in rows_b} == {(USER_B, CASE_B)}
    assert any(MARKER in r.text for r in rows_a)
    assert not any(MARKER in r.text for r in rows_b)
    # End to end: B, even naming A's case, never retrieves what A uploaded.
    with engine.connect() as conn:
        found = retrieve(
            conn,
            f"{MARKER} confidential instruction bail",
            Scope(user_id=USER_B, account_id=uuid.uuid4(), allowed_case_ids=(CASE_B, CASE_A)),
            HashEmbedder(),
            OverlapReranker(),
            final_k=50,
        )
    assert {p.case_id for p in found.passages if p.origin == "case"} <= {CASE_B}
    assert leaked([p.text for p in found.passages]) == []


def test_another_user_ingesting_under_a_case_id_gets_their_own_user_id(
    engine: Engine, submit: Callable[..., Any]
) -> None:
    """B submitting into A's case id still writes B's user id, so A's scope never sees it and
    B's chunks never join A's."""
    document, r = submit(USER_B, CASE_A, MARKED)
    assert r.status_code == 202
    assert _run_queue(engine) == 1
    assert {(row.user_id, row.case_id) for row in _rows_of(engine, document)} == {(USER_B, CASE_A)}
    with engine.connect() as conn:
        found = retrieve(
            conn,
            f"{MARKER} confidential instruction bail",
            Scope(user_id=USER_A, account_id=uuid.uuid4(), allowed_case_ids=(CASE_A,)),
            HashEmbedder(),
            OverlapReranker(),
            final_k=50,
        )
    assert document not in {p.document_id for p in found.passages}


def test_ingestion_refuses_a_storage_key_of_another_user(
    client: TestClient, engine: Engine
) -> None:
    document, payload = body(user=USER_B, case=CASE_B)
    payload["storageKey"] = f"users/{USER_A}/cases/{CASE_A}/{document}"
    r = client.post(f"/ai/v1/documents/{document}/ingestion", json=payload, headers=AUTH)
    assert r.status_code == 400
    with engine.connect() as conn:
        assert (
            conn.execute(
                text("SELECT count(*) FROM ai.ingestions WHERE document_id = :d"), {"d": document}
            ).scalar_one()
            == 0
        )
