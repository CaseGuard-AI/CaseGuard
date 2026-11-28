"""The evaluation runner (#276, PRD §11, FR-EVAL-4, FR-EVAL-6).

Fakes only: no network and no real models. The metric functions and the baseline wiring are
tested without a database; one end-to-end test runs B1 and B2 over a tiny corpus when
AI_TEST_DATABASE_URL is set, and checks that the run writes nothing to the trust store.
"""

from __future__ import annotations

import json
import os
import re
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, create_engine, text

from caseguard_ai.eval import run as ev
from caseguard_ai.gateway.client import ChatResult, GatewayError
from caseguard_ai.research import answer
from caseguard_ai.research.answer import DEFAULT_PIPELINE, PipelineConfig
from caseguard_ai.retrieval import hybrid
from caseguard_ai.retrieval.hybrid import Passage, Retrieval, Scope
from caseguard_ai.trust.support import StubSupportChecker

AI_URL = os.environ.get("AI_TEST_DATABASE_URL")

ROW_302 = {
    "id": "dev-900",
    "question": "What is the punishment of qatl-i-amd?",
    "domain": "criminal",
    "answerable": True,
    "gold": [{"act": "PPC", "section": "302", "heading": "Punishment of qatl-i-amd"}],
    "reference_answer": "be punished with death as qisas",
    "as_of": None,
}
ROW_NONE = {
    "id": "dev-901",
    "question": "What does the Space Mining Act say about asteroids?",
    "domain": "civil",
    "answerable": False,
    "gold": [],
    "reference_answer": None,
    "as_of": None,
    "absent_terms": ["Space Mining Act"],
}


# ── fakes ──────────────────────────────────────────────────────────────────────────────────


class FakeGateway:
    def __init__(self, reply: Callable[[list[dict[str, str]]], str]) -> None:
        self.reply = reply
        self.calls: list[list[dict[str, str]]] = []
        self.last: ChatResult | None = None

    def provider_for(self, role: str, allowed: list[str] | None, override: Any = None) -> object:
        return object()

    def chat(
        self, role: str, messages: list[dict[str, str]], allowed: list[str] | None, **_: Any
    ) -> ChatResult:
        self.calls.append(messages)
        self.last = ChatResult(self.reply(messages), "ollama", "qwen2.5:7b", 7, "stop", {})
        return self.last

    def close(self) -> None:
        pass


class NoEngine:
    """An engine that must not be touched."""

    def connect(self) -> Any:
        raise AssertionError("B0 must not touch the database")

    begin = connect


class FakeEmbedder:
    model_id = "fake/embed"
    revision = "1"

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [[0.0] for _ in texts]


class FakeReranker:
    model_id = "fake/rerank"

    def __init__(self) -> None:
        self.calls = 0

    def score(self, question: str, texts: list[str]) -> list[float]:
        self.calls += 1
        return [float(len(t)) for t in texts]  # longer text first


def passage(n: int, title: str = "Pakistan Penal Code, 1860", section: str = "302") -> Passage:
    return Passage(
        origin="corpus",
        chunk_id=uuid.UUID(int=n),
        document_id=uuid.UUID(int=1000 + n),
        text="x" * n,
        locator=f"s. {section}",
        section_id=section,
        headnote_only=False,
        third_party=False,
        title=title,
    )


# ── matching ───────────────────────────────────────────────────────────────────────────────


def test_section_keys_ignore_dashes_and_case() -> None:
    assert ev.section_key("22-A") == ev.section_key("22a") == "22A"
    assert ev.section_key(None) is None


@pytest.mark.parametrize(
    ("title", "code"),
    [
        ("Pakistan Penal Code, 1860", "PPC"),
        ("Code of Criminal Procedure, 1898", "CrPC"),
        ("Code of Civil Procedure, 1908", "CPC"),
        ("The Contract Act, 1872", "CA"),
        ("Limitation Act, 1908", "LA"),
        ("Professions Tax Limitation Act, 1977", "PTLA"),
        ("A (Appellant) VS The State 7", None),
        (None, None),
    ],
)
def test_act_of_title(title: str | None, code: str | None) -> None:
    assert ev.act_of_title(title) == code


def test_mentioned_sections_reads_prose_citations() -> None:
    text_ = (
        "Under section 302 of the Pakistan Penal Code, qatl-i-amd is punishable with death. "
        "Bail is governed by s. 497 Cr.P.C. and s. 22-A CrPC. Section 10 of the Contract Act, "
        "1872 defines contracts; see also the Limitation Act, 1908, section 5, and section 3 of "
        "the Professions Tax Limitation Act. Article 117 of the Qanun-e-Shahadat Order applies. "
        "Again, section 302 PPC."
    )
    assert ev.mentioned_sections(text_) == [
        ("PPC", "302"),
        ("CrPC", "497"),
        ("CrPC", "22A"),
        ("CA", "10"),
        ("LA", "5"),
        ("PTLA", "3"),
        ("QSO", "117"),
    ]
    assert ev.mentioned_sections("The law is unclear.") == []


# ── scoring ────────────────────────────────────────────────────────────────────────────────


def test_an_answer_citing_the_gold_is_correct() -> None:
    s = ev.score(
        ROW_302,
        ev.Outcome(True, [("PPC", "302", "verified"), ("PPC", "303", "verified")], latency_ms=10),
    )
    assert s["correct"] and s["not_supported_correct"]
    assert s["gold_recall"] == 1.0
    assert s["unflagged_incorrect"] == 1  # the verified s. 303 misses the gold


def test_an_incorrect_citation_the_trust_layer_flagged_is_not_unflagged() -> None:
    s = ev.score(ROW_302, ev.Outcome(True, [("PPC", "303", "needs_review")], latency_ms=1))
    assert not s["correct"] and s["unflagged_incorrect"] == 0


def test_not_supported_is_correct_on_an_unanswerable_row() -> None:
    declined = ev.score(ROW_NONE, ev.Outcome(False, [], latency_ms=1))
    assert declined["correct"] and declined["not_supported_correct"]
    assert declined["gold_recall"] is None
    answered = ev.score(ROW_NONE, ev.Outcome(True, [("CA", "10", "verified")], latency_ms=1))
    assert not answered["correct"] and answered["unflagged_incorrect"] == 1


def test_b0_citations_have_no_status_so_every_wrong_one_is_unflagged() -> None:
    s = ev.score(ROW_302, ev.Outcome(True, [("PPC", "302", None), ("PPC", "300", None)], 1))
    assert s["correct"] and s["unflagged_incorrect"] == 1


def test_aggregate() -> None:
    scores = [
        ev.score(ROW_302, ev.Outcome(True, [("PPC", "302", "verified")], latency_ms=100)),
        ev.score(ROW_302, ev.Outcome(False, [], latency_ms=300)),
        ev.score(ROW_NONE, ev.Outcome(False, [], latency_ms=200)),
        ev.score(ROW_NONE, ev.Outcome(False, [], latency_ms=50, error="GatewayError: x")),
    ]
    m = ev.aggregate(scores)
    assert m["questions"] == 4 and m["errors"] == 1
    assert m["citation_correctness"] == 0.5  # the failed row is wrong, not "not supported"
    assert m["citation_correctness_answerable"] == 0.5
    assert m["citation_precision"] == 1.0
    assert m["not_supported_accuracy"] == 0.5
    assert m["unanswerable_declined"] == 1.0
    assert m["answerable_declined"] == 0.5
    assert m["unflagged_incorrect"] == 0
    assert m["statuses"] == {"verified": 1}
    assert m["latency_ms"] == {"mean": 200, "p50": 200, "p95": 300, "max": 300}


# ── baseline wiring ────────────────────────────────────────────────────────────────────────


@pytest.fixture
def fake_search(monkeypatch: pytest.MonkeyPatch) -> dict[str, int]:
    calls = {"dense": 0, "sparse": 0}
    pool = {("corpus", uuid.UUID(int=n)): passage(n) for n in range(1, 13)}

    def dense(*_: Any, **__: Any) -> list[tuple[Any, float]]:
        calls["dense"] += 1
        return [(("corpus", uuid.UUID(int=n)), 1.0 - n / 100) for n in range(1, 13)]

    def sparse(*_: Any, **__: Any) -> list[tuple[Any, float]]:
        calls["sparse"] += 1
        return [(("corpus", uuid.UUID(int=n)), float(n)) for n in range(12, 0, -1)]

    monkeypatch.setattr(hybrid, "check_corpus", lambda *_: None)
    monkeypatch.setattr(hybrid, "dense_search", dense)
    monkeypatch.setattr(hybrid, "sparse_search", sparse)
    monkeypatch.setattr(hybrid, "_passages", lambda _c, keys, _s: {k: pool[k] for k in keys})
    return calls


SCOPE = Scope(user_id=uuid.uuid4(), account_id=uuid.uuid4())


def test_dense_only_runs_no_sparse_search_no_fusion_and_no_rerank(
    fake_search: dict[str, int],
) -> None:
    reranker = FakeReranker()
    found = hybrid.retrieve(
        None,  # type: ignore[arg-type]
        "q",
        SCOPE,
        FakeEmbedder(),
        reranker,
        mode="dense",
        rerank=False,
    )
    assert fake_search == {"dense": 1, "sparse": 0}
    assert reranker.calls == 0
    assert [p.chunk_id.int for p in found.passages] == list(range(1, 9))  # dense order, top 8
    assert found.sparse == found.fused == found.reranked == []
    assert len(found.dense) == 12


def test_the_default_retrieval_is_hybrid_with_rerank(fake_search: dict[str, int]) -> None:
    reranker = FakeReranker()
    found = hybrid.retrieve(None, "q", SCOPE, FakeEmbedder(), reranker)  # type: ignore[arg-type]
    assert fake_search == {"dense": 1, "sparse": 1}
    assert reranker.calls == 1
    assert [p.chunk_id.int for p in found.passages] == list(range(12, 4, -1))  # longest text
    assert len(found.fused) == 12 and len(found.reranked) == 8


def test_b0_passes_no_passages_and_never_retrieves() -> None:
    gateway = FakeGateway(lambda _m: "ANSWER:\nUnder section 302 of the Pakistan Penal Code.")
    g = answer.generate(
        NoEngine(),  # type: ignore[arg-type]
        ev.question_for(ROW_302, None),
        gateway=gateway,  # type: ignore[arg-type]
        embedder=FakeEmbedder(),
        reranker=FakeReranker(),
        support_checker=StubSupportChecker(),
        config=ev.BASELINES["B0"],
    )
    (messages,) = gateway.calls
    assert messages[0]["content"] == answer.b0_prompt.SYSTEM
    assert "Passages:" not in messages[-1]["content"]
    assert "[p:" not in messages[-1]["content"]
    assert g.found.passages == [] and g.models["prompt"] == "answer-b0-v1"
    assert g.models["pipeline"] == "none"


@pytest.mark.parametrize(
    ("baseline", "mode", "rerank"), [("B1", "dense", False), ("B2", "hybrid", True)]
)
def test_the_baselines_reach_retrieve(
    monkeypatch: pytest.MonkeyPatch, baseline: str, mode: str, rerank: bool
) -> None:
    seen: dict[str, Any] = {}

    def fake_retrieve(*_: Any, **kwargs: Any) -> Retrieval:
        seen.update(kwargs)
        return Retrieval(passages=[])

    class Engine_:
        def connect(self) -> Any:
            return self

        def __enter__(self) -> Any:
            return self

        def __exit__(self, *_: Any) -> None:
            pass

    monkeypatch.setattr(answer, "retrieve", fake_retrieve)
    g = answer.generate(
        Engine_(),  # type: ignore[arg-type]
        ev.question_for(ROW_302, None),
        gateway=FakeGateway(lambda _m: ""),  # type: ignore[arg-type]
        embedder=FakeEmbedder(),
        reranker=FakeReranker(),
        support_checker=StubSupportChecker(),
        config=ev.BASELINES[baseline],
    )
    assert (seen["mode"], seen["rerank"]) == (mode, rerank)
    # Production traces keep their shape: no pipeline key unless a baseline changed something.
    assert ("pipeline" in g.models) == (baseline != "B2")
    assert ("reranker" in g.models) == rerank


def test_the_default_pipeline_is_b2() -> None:
    assert ev.BASELINES["B2"] == DEFAULT_PIPELINE == PipelineConfig("hybrid", True)
    assert DEFAULT_PIPELINE.label == "hybrid+rerank"


def test_a_b0_question_is_scored_from_its_prose() -> None:
    gateway = FakeGateway(
        lambda _m: "ANSWER:\nUnder section 302 of the Pakistan Penal Code, death as qisas."
    )
    p = ev.Pipeline(
        NoEngine(),
        gateway,
        FakeEmbedder(),
        FakeReranker(),
        StubSupportChecker(),
        ev.BASELINES["B0"],
    )
    (s,) = ev.run_rows([ROW_302], p)
    assert s["correct"] and s["citations"][0]["status"] is None
    assert s["generation_ms"] == 7 and s["model"] == "qwen2.5:7b"
    declining = ev.Pipeline(
        NoEngine(),
        FakeGateway(lambda _m: "NOT_ANSWERABLE"),
        FakeEmbedder(),
        FakeReranker(),
        StubSupportChecker(),
        ev.BASELINES["B0"],
    )
    (s,) = ev.run_rows([ROW_NONE], declining)
    assert s["correct"] and not s["answered"]


def test_a_provider_failure_marks_the_row_and_the_run_goes_on() -> None:
    def boom(_m: Any) -> str:
        raise GatewayError("ollama", "HTTP 500")

    p = ev.Pipeline(
        NoEngine(),
        FakeGateway(boom),
        FakeEmbedder(),
        FakeReranker(),
        StubSupportChecker(),
        ev.BASELINES["B0"],
    )
    scores = ev.run_rows([ROW_302, ROW_NONE], p, errors=(GatewayError,))
    assert [s["error"] is not None for s in scores] == [True, True]
    assert ev.aggregate(scores)["errors"] == 2


# ── the run file ───────────────────────────────────────────────────────────────────────────


class FakeSettings:
    llm_generation_model = "qwen2.5:7b"
    llm_generation_provider = ""
    llm_generation_base_url = "http://localhost:11434/v1"
    llm_generation_max_tokens = 4096
    llm_judge_model = "judge"
    llm_judge_provider = ""
    llm_judge_max_tokens = 1024
    embedding_model = "BAAI/bge-m3"
    embedding_revision = "e"
    reranker_model = "BAAI/bge-reranker-v2-m3"
    reranker_revision = "r"
    support_model = "nli"
    support_revision = "s"
    support_pass_threshold = 0.7
    support_fail_threshold = 0.7
    support_llm_fallback = True
    support_llm_pass_floor = 0.2


def _run(baseline: str, tmp_path: Path) -> dict[str, Any]:
    from datetime import UTC, datetime

    scores = [ev.score(ROW_302, ev.Outcome(True, [("PPC", "302", "verified")], 5, model="m"))]
    path = tmp_path / "dev.jsonl"
    path.write_text(json.dumps(ROW_302) + "\n", encoding="utf-8")
    return ev.build_run(
        started=datetime(2026, 11, 29, 10, 0, 0, tzinfo=UTC),
        finished=datetime(2026, 11, 29, 10, 1, 0, tzinfo=UTC),
        config=ev.configuration(
            baseline, ev.BASELINES[baseline], FakeSettings(), StubSupportChecker()
        ),
        testset=ev.testset_state(path, "dev"),
        corpus={"label": "eval-frozen-2", "chunks": 3},
        git={"commit": "abc", "branch": "x", "dirty": False},
        allowed_providers=None,
        limit=1,
        scores=scores,
    )


def test_the_run_file_records_its_configuration(tmp_path: Path) -> None:
    out = ev.write_run(tmp_path / "runs", _run("B2", tmp_path))
    assert out.name == "20261129T100000Z-B2.json"
    run = json.loads(out.read_text(encoding="utf-8"))
    assert set(run) == {
        "format",
        "started_at",
        "finished_at",
        "config",
        "testset",
        "corpus",
        "code",
        "allowed_providers",
        "stored_traces",
        "metrics",
        "questions",
    }
    config = run["config"]
    assert config["baseline"] == "B2" and config["verifier_version"]
    assert config["prompts"] == {"answer": "answer-v1", "support": "support-v1"}
    assert config["models"]["generation"]["model"] == "qwen2.5:7b"
    assert config["models"]["generation"]["temperature"] == 0.0
    assert set(config["models"]) == {"generation", "embedding", "support", "judge", "reranker"}
    assert config["pipeline"]["rrf_k"] == 60 and config["observed_generation_models"] == ["m"]
    assert re.fullmatch(r"[0-9a-f]{64}", run["testset"]["sha256"])
    assert run["corpus"]["label"] == "eval-frozen-2" and run["code"]["commit"] == "abc"
    assert run["stored_traces"] is False
    assert run["metrics"]["citation_correctness"] == 1.0
    assert run["questions"][0]["id"] == "dev-900"


def test_b0_and_b1_record_only_the_models_they_use(tmp_path: Path) -> None:
    b0 = _run("B0", tmp_path)["config"]
    assert set(b0["models"]) == {"generation"} and b0["prompts"] == {"answer": "answer-b0-v1"}
    b1 = _run("B1", tmp_path)["config"]
    assert "reranker" not in b1["models"] and "sparse_k" not in b1["pipeline"]


def test_compare_prints_one_row_per_run(tmp_path: Path) -> None:
    runs = [_run("B1", tmp_path), _run("B2", tmp_path)]
    runs[1]["code"]["commit"] = "def"
    table = ev.compare(runs, ["a.json", "b.json"])
    lines = table.splitlines()
    assert lines[0].split()[:4] == ["run", "base", "split", "n"]
    assert lines[1].split()[:2] == ["a.json", "B1"] and lines[2].split()[:2] == ["b.json", "B2"]
    assert "the runs differ in commits" in table


def test_a_corpus_that_is_not_its_pin_is_reported() -> None:
    live = {"label": "eval-frozen-2", "meta": {"chunker_version": "1"}, "alembic_revision": "0003"}
    assert ev.label_mismatch(live) == ["chunker_version=1 (pin 2)"]
    live["meta"] = {"chunker_version": "2"}
    assert ev.label_mismatch(live) == []
    assert ev.label_mismatch({"label": "my-local-corpus"}) == []


def test_the_cli_defaults_to_dev_and_b2() -> None:
    args = ev.parse_args(["--"])
    assert (args.command, args.baseline, args.heldout, args.limit) == ("run", "B2", False, None)
    args = ev.parse_args(["--baseline", "all", "--limit", "3", "--heldout"])
    assert (args.baseline, args.limit, args.heldout) == ("all", 3, True)
    args = ev.parse_args(["compare", "a.json"])
    assert args.command == "compare" and args.runs == ["a.json"]


def test_the_split_files_load() -> None:
    path, rows = ev.load_rows(heldout=False)
    assert path.name == "dev.jsonl" and len(rows) == 60
    path, rows = ev.load_rows(heldout=True)
    assert path.name == "heldout.jsonl" and len(rows) == 40
    assert ev.testset_state(path, "heldout")["matches_frozen"] is True


# ── end to end, on a tiny corpus ───────────────────────────────────────────────────────────

PPC = (
    "WHEREAS it is expedient; It is hereby enacted as follows:__\n"
    "301. Culpable homicide by causing death of person other than person intended.\n"
    "302. Punishment of qatl-i-amd. Whoever commits qatl-i-amd shall,\n"
    "subject to the provisions of this Chapter, be punished with death as qisas.\n"
    "303. Qatl committed under the influence of extreme provocation. Whoever commits qatl.\n"
)


@pytest.fixture
def corpus() -> Iterator[Engine]:
    from alembic import command
    from alembic.config import Config

    from caseguard_ai.config import _sqlalchemy_url
    from caseguard_ai.ingest.embed import run
    from caseguard_ai.ingest.embedder import HashEmbedder
    from caseguard_ai.ingest.load import load
    from tests.test_load import record

    url = _sqlalchemy_url(AI_URL or "")
    cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    cfg.attributes["url"] = url
    command.upgrade(cfg, "head")
    eng = create_engine(url)
    reset = "TRUNCATE corpus.documents, corpus.corpus_meta, ai.answer_traces CASCADE"
    with eng.begin() as conn:
        conn.execute(text(reset))
    load(eng, [record(full_text=PPC, content_hash="h-ppc")], "p@1")
    run(eng, HashEmbedder())
    yield eng
    with eng.begin() as conn:
        conn.execute(text(reset))
    eng.dispose()


def cites_302(messages: list[dict[str, str]]) -> str:
    user = messages[-1]["content"]
    n = next(int(m) for m, h in re.findall(r"^\[p:(\d+)\] (.*)$", user, re.M) if "s. 302" in h)
    return f'ANSWER:\nQatl-i-amd is punished with death as qisas [[p:{n}]].\nQUOTES:\n[p:{n}] "be punished with death as qisas"'


@pytest.mark.skipif(not AI_URL, reason="needs AI_TEST_DATABASE_URL (set in CI)")
@pytest.mark.parametrize("baseline", ["B1", "B2"])
def test_a_baseline_end_to_end_writes_no_trace(corpus: Engine, baseline: str) -> None:
    from caseguard_ai.ingest.embedder import HashEmbedder
    from caseguard_ai.retrieval.reranker import OverlapReranker

    p = ev.Pipeline(
        corpus,
        FakeGateway(cites_302),
        HashEmbedder(),
        OverlapReranker(),
        StubSupportChecker(),
        ev.BASELINES[baseline],
    )
    (s,) = ev.run_rows([ROW_302], p)
    assert s["error"] is None and s["answered"] and s["correct"], s
    assert s["citations"][0]["act"] == "PPC" and s["citations"][0]["section"] == "302"
    assert s["gold_retrieved"] is True
    assert (s["retrieved"]["sparse"] > 0) == (baseline == "B2")
    with corpus.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM ai.answer_traces")).scalar_one() == 0
        assert conn.execute(text("SELECT count(*) FROM ai.citations")).scalar_one() == 0
    state = ev.corpus_state(corpus, "eval-frozen-2")
    assert state["chunks"] > 0 and state["meta"]["embedding_model"] == HashEmbedder.model_id
