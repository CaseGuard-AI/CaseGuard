"""Unit & DB integration tests for KG defect repairs, legal-status safety & GraphRAG (plan 0093)."""

from __future__ import annotations

import os
import uuid
from datetime import date
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, text

from caseguard_ai.config import _sqlalchemy_url
from caseguard_ai.graph.build import build, section_label
from caseguard_ai.graph.citations import find_sections, normalise_court
from caseguard_ai.graph.expand import (
    evaluate_status_edges,
    expand_and_constrain,
    graph_legal_status,
)
from caseguard_ai.ingest.embed import run as embed_run
from caseguard_ai.ingest.embedder import HashEmbedder
from caseguard_ai.ingest.load import load
from caseguard_ai.research.store import get_source
from caseguard_ai.retrieval.hybrid import CASE, CORPUS, Passage
from tests.test_load import judgment, record

AI_URL = os.environ.get("AI_TEST_DATABASE_URL")
SERVICE_DIR = Path(__file__).resolve().parents[1]
pytestmark_db = pytest.mark.skipif(not AI_URL, reason="needs AI_TEST_DATABASE_URL")


# ── Pure unit tests (Tier A, no database) ───────────────────────────────────────────────────


def test_civil_seed_acts_and_compound_section_lists_parsed() -> None:
    text_ = (
        "Relied on ss. 302, 324, 34 PPC, u/s 489-F/34 PPC, sections 10 and 23 of the "
        "Contract Act, 1872, section 42 Specific Relief Act, and section 3 of the Limitation Act."
    )
    labels = [r.label for r in find_sections(text_)]
    assert labels == [
        "s.302 PPC",
        "s.324 PPC",
        "s.34 PPC",
        "s.489F PPC",
        "s.10 CA",
        "s.23 CA",
        "s.42 SRA",
        "s.3 LA",
    ]


def test_hyphen_section_label_matches_citation_label_identically() -> None:
    # Fixes the hyphen split bug between citations.py ("s.489F PPC") and build.py ("s.489-F PPC").
    cit_label = find_sections("u/s 489-F PPC")[0].label
    amend_label = section_label("PPC", "489-F")
    assert cit_label == amend_label == "s.489F PPC"


def test_court_normalisation_deduplicates_aliases() -> None:
    assert normalise_court("Sindh High Court") == ("court:SHC", "Sindh High Court")
    assert normalise_court("High Court of Sindh") == ("court:SHC", "Sindh High Court")
    assert normalise_court("SHC") == ("court:SHC", "Sindh High Court")
    assert normalise_court("Supreme Court of Pakistan") == ("court:SC", "Supreme Court of Pakistan")


def test_unverified_overrules_never_triggers_blocking_flag() -> None:
    res = evaluate_status_edges(
        [
            {
                "id": uuid.uuid4(),
                "type": "OVERRULES",
                "verification_status": "unverified",
                "human_confirmed": False,
                "extraction_method": "regex",
                "confidence": 0.7,
                "valid_from": date(2022, 1, 1),
                "valid_to": None,
                "src_label": "2022 SCMR 9",
                "provenance_doc_id": uuid.uuid4(),
            }
        ],
        as_of=date(2025, 1, 1),
    )
    assert res.blocking_flags == ()
    assert res.non_blocking_flags == ()
    assert len(res.informational_edges) == 1


def test_routine_amendments_never_auto_block() -> None:
    res = evaluate_status_edges(
        [
            {
                "id": uuid.uuid4(),
                "type": "AMENDS",
                "verification_status": "verified",
                "human_confirmed": True,
                "extraction_method": "human",
                "confidence": 1.0,
                "valid_from": date(2020, 1, 1),
                "valid_to": None,
                "src_label": "Criminal Law Amendment Act 2020",
                "provenance_doc_id": uuid.uuid4(),
            }
        ],
        as_of=date(2025, 1, 1),
    )
    assert res.blocking_flags == ()
    assert res.non_blocking_flags == ()
    assert len(res.authoritative_edges) == 1


def test_verified_overrules_respects_law_as_of_temporal_boundary() -> None:
    edge = {
        "id": uuid.uuid4(),
        "type": "OVERRULES",
        "verification_status": "unverified",
        "human_confirmed": False,
        "extraction_method": "metadata",
        "confidence": 1.0,  # explicit source-metadata OVERRULES
        "valid_from": date(2022, 2, 2),
        "valid_to": None,
        "src_label": "2022 SCMR 9",
        "provenance_doc_id": uuid.uuid4(),
    }
    before = evaluate_status_edges([edge], as_of=date(2021, 12, 31))
    assert before.blocking_flags == ()
    assert before.non_blocking_flags == ("amended_since",)

    after = evaluate_status_edges([edge], as_of=date(2024, 1, 1))
    assert after.blocking_flags == ("overruled",)


def test_conflicting_verified_repeal_and_later_amendment_raises_conflict() -> None:
    res = evaluate_status_edges(
        [
            {
                "id": uuid.uuid4(),
                "type": "REPEALS",
                "verification_status": "verified",
                "human_confirmed": True,
                "extraction_method": "human",
                "confidence": 1.0,
                "valid_from": date(2020, 1, 1),
                "valid_to": None,
                "src_label": "Repealing Act 2020",
                "provenance_doc_id": uuid.uuid4(),
            },
            {
                "id": uuid.uuid4(),
                "type": "AMENDS",
                "verification_status": "verified",
                "human_confirmed": True,
                "extraction_method": "human",
                "confidence": 1.0,
                "valid_from": date(2021, 1, 1),
                "valid_to": None,
                "src_label": "Amending Act 2021",
                "provenance_doc_id": uuid.uuid4(),
            },
        ],
        as_of=date(2025, 1, 1),
    )
    assert "repealed" in res.blocking_flags
    assert "conflict" in res.blocking_flags


# ── Scratch PostgreSQL integration tests (Tier B) ───────────────────────────────────────────


@pytest.fixture
def graph_engine():
    url = _sqlalchemy_url(AI_URL or "")
    cfg = Config(str(SERVICE_DIR / "alembic.ini"))
    cfg.attributes["url"] = url
    command.upgrade(cfg, "head")
    eng = create_engine(url)
    reset = "TRUNCATE corpus.documents, corpus.corpus_meta, corpus.graph_entities, ai.answer_traces CASCADE"
    with eng.begin() as conn:
        conn.execute(text(reset))
    yield eng
    with eng.begin() as conn:
        conn.execute(text(reset))
    eng.dispose()


@pytestmark_db
def test_build_emits_all_five_entity_types_dedups_connected_cases_and_expands(
    graph_engine: Engine,
) -> None:
    docs = [
        record(
            id="pakistan_code-ca",
            title="The Contract Act, 1872",
            source_url="https://pakistancode.gov.pk/english/ca",
            full_text=(
                "WHEREAS it is expedient; It is hereby enacted as follows:__\n"
                "9. Promises, express and implied. In so far as the proposal or acceptance of any promise is made in words, the promise is said to be express.\n"
                "10. What agreements are contracts. All agreements are contracts if made by free consent of parties competent to contract.\n"
            ),
            content_hash="h-ca",
        ),
        judgment(
            1,
            title="Alpha vs Beta",
            citation="2020 SCMR 500",
            court="Sindh High Court",
            judgment_date="2020-05-01",
            full_text="Free consent under section 10 of the Contract Act, 1872 is essential.",
            connected_cases=["2021 YLR 88"],
            content_hash="h-g1",
        ),
        judgment(
            2,
            title="Gamma vs Delta",
            citation="2021 YLR 88",
            court="High Court of Sindh",
            judgment_date="2021-06-01",
            full_text="Connected civil appeal regarding contract enforceability.",
            connected_cases=["2020 SCMR 500"],  # mutual reference must deduplicate to ONE edge
            raw={"file_status": "ok", "headnote_only": False, "overrules": ["2020 SCMR 500"]},
            content_hash="h-g2",
        ),
    ]
    load(graph_engine, docs, "p@1")
    embed_run(graph_engine, HashEmbedder())
    build(graph_engine)

    with graph_engine.connect() as conn:
        types = {
            r[0] for r in conn.execute(text("SELECT DISTINCT type FROM corpus.graph_entities"))
        }
        assert {"statute", "section", "judgment", "court"} <= types

        # Mutual CONNECTED_CASE references collapse to exactly 1 canonical edge.
        conn_count = conn.execute(
            text("SELECT count(*) FROM corpus.graph_edges WHERE type = 'CONNECTED_CASE'")
        ).scalar_one()
        assert conn_count == 1

        # Seed expansion from Alpha vs Beta (judgment 1) discovers Contract Act s.10 & Gamma vs Delta.
        row = (
            conn.execute(
                text(
                    "SELECT c.id AS chunk_id, c.document_id, c.text, c.locator, c.section_id, "
                    "c.headnote_only, c.third_party, d.title, d.official_url, d.kind, d.retrieved_at "
                    "FROM corpus.chunks c JOIN corpus.documents d ON d.id = c.document_id "
                    "WHERE d.citation = '2020 SCMR 500' LIMIT 1"
                )
            )
            .mappings()
            .first()
        )
        assert row is not None
        seed = Passage(origin=CORPUS, **row)
        # Private case chunk passed alongside seed must be ignored by graph expansion (FR-CASE-6).
        fake_case = Passage(
            origin=CASE,
            chunk_id=uuid.uuid4(),
            document_id=uuid.uuid4(),
            text="private case",
            locator=None,
            section_id=None,
            headnote_only=False,
            third_party=False,
        )

        expansion = expand_and_constrain(conn, [seed, fake_case], law_as_of=date(2025, 1, 1))
        assert expansion.expanded_statutes >= 1
        assert expansion.expanded_judgments >= 1
        assert all(
            p.graph_provenance and p.graph_provenance["graphDerived"] for p in expansion.passages
        )

        # FR-TRUST-7: Alpha vs Beta is overruled by Gamma vs Delta (2021-06-01).
        st_after = graph_legal_status(conn, [seed], law_as_of=date(2025, 1, 1))
        assert "overruled" in st_after[seed.chunk_id].blocking_flags
        st_before = graph_legal_status(conn, [seed], law_as_of=date(2020, 12, 31))
        assert "overruled" not in st_before[seed.chunk_id].blocking_flags

        # FR-RES-7: exact source passage lookup returns real excerpt without fabricating URLs.
        ca_id = conn.execute(
            text("SELECT id FROM corpus.documents WHERE title = 'The Contract Act, 1872'")
        ).scalar_one()
        src_found = get_source(conn, ca_id, section_id="10")
        assert src_found is not None and src_found["exactPassageFound"] is True
        assert "free consent" in src_found["excerpt"].lower()
        src_missing = get_source(conn, ca_id, section_id="999")
        assert src_missing is not None and src_missing["exactPassageFound"] is False
