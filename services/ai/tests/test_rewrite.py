"""The statute-vocabulary rewrite (#303, plan 0089). Fakes only, no network or database."""

from __future__ import annotations

import dataclasses
import uuid
from typing import Any

import pytest

from caseguard_ai.eval import run as ev
from caseguard_ai.gateway.client import GatewayError
from caseguard_ai.research import answer
from caseguard_ai.research.answer import DEFAULT_PIPELINE, PipelineConfig
from caseguard_ai.research.prompts import rewrite_v1, translate_v2
from caseguard_ai.retrieval.hybrid import Retrieval, Scope
from caseguard_ai.trust.support import StubSupportChecker
from tests.test_eval_run import FakeEmbedder, FakeGateway, FakeReranker, FakeSettings

QUESTION = "My brother says I am not our father's heir. Can a court say I am?"
TERMS = "suit for declaration of legal character as heir, Specific Relief Act"
ROMAN = "Bhai kehta hai main abbu ka waris nahi hoon. Kya court keh sakti hai?"
ENGLISH = "My brother says I am not father's heir. Can the court say I am?"
REWRITE = DEFAULT_PIPELINE  # on by default since the dev sweep (plan 0089)
NO_REWRITE = PipelineConfig(rewrite=False)


class _Engine:
    def connect(self) -> Any:
        return self

    def __enter__(self) -> Any:
        return self

    def __exit__(self, *_: Any) -> None:
        pass


def _scripted(messages: list[dict[str, str]]) -> str:
    if messages[0]["content"] == rewrite_v1.SYSTEM:
        return f"Search terms: {TERMS}\n"
    if messages[0]["content"] == translate_v2.SYSTEM:
        return f"English: {ENGLISH}"
    return "NOT_ANSWERABLE"


def _generate(
    monkeypatch: pytest.MonkeyPatch,
    question: str,
    config: PipelineConfig,
    reply: Any = _scripted,
) -> tuple[answer.Generated, FakeGateway, dict[str, Any]]:
    seen: dict[str, Any] = {}

    def fake_retrieve(_conn: Any, q: str, *_: Any, **kwargs: Any) -> Retrieval:
        seen["question"] = q
        seen.update(kwargs)
        return Retrieval(passages=[])

    monkeypatch.setattr(answer, "retrieve", fake_retrieve)
    gateway = FakeGateway(reply, rewrites=True)
    q = answer.Question(uuid.uuid4(), question, Scope(uuid.uuid4(), uuid.uuid4()))
    g = answer.generate(
        _Engine(),  # type: ignore[arg-type]
        q,
        gateway=gateway,  # type: ignore[arg-type]
        embedder=FakeEmbedder(),  # type: ignore[arg-type]
        reranker=FakeReranker(),  # type: ignore[arg-type]
        support_checker=StubSupportChecker(),
        config=config,
    )
    return g, gateway, seen


def test_the_rewrite_is_searched_next_to_the_question(monkeypatch: pytest.MonkeyPatch) -> None:
    g, gateway, seen = _generate(monkeypatch, QUESTION, REWRITE)
    (call,) = gateway.calls  # nothing retrieved, so only the rewrite ran
    assert call[0]["content"] == rewrite_v1.SYSTEM
    assert call[1]["content"] == f"Question: {QUESTION}\nSearch terms:"
    # The question itself is still what the floors, the trace and the cross-encoder read.
    assert seen["question"] == QUESTION and seen["extra_queries"] == [TERMS]
    assert g.models["rewrite_prompt"] == "rewrite-v1" and g.models["search_query"] == TERMS
    assert g.models["rewrite_model"] == "qwen2.5:7b"
    assert "pipeline" not in g.models  # production traces keep their shape


def test_a_translated_question_is_rewritten_from_its_english(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    g, gateway, seen = _generate(monkeypatch, ROMAN, REWRITE)
    translate_call, rewrite_call = gateway.calls
    assert translate_call[0]["content"] == translate_v2.SYSTEM
    assert rewrite_call[1]["content"] == f"Question: {ENGLISH}\nSearch terms:"
    assert seen["question"] == ENGLISH and seen["extra_queries"] == [TERMS]
    assert g.models["question_en"] == ENGLISH and g.models["search_query"] == TERMS


def test_the_rewrite_is_on_by_default_and_can_be_turned_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert DEFAULT_PIPELINE.rewrite is True
    g, gateway, seen = _generate(monkeypatch, QUESTION, NO_REWRITE)
    assert gateway.calls == [] and seen["extra_queries"] == []
    assert g.models["pipeline"] == "hybrid+rerank"
    assert not {"rewrite_prompt", "rewrite_model", "search_query"} & set(g.models)


def test_dense_retrieval_never_rewrites(monkeypatch: pytest.MonkeyPatch) -> None:
    config = PipelineConfig(retrieval="dense", rerank=False, rewrite=True)
    g, gateway, seen = _generate(monkeypatch, QUESTION, config)
    assert gateway.calls == [] and seen["extra_queries"] == []
    assert config.label == "dense"


def test_a_failed_rewrite_searches_the_question_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(messages: list[dict[str, str]]) -> str:
        raise GatewayError("ollama", "timeout")

    g, _, seen = _generate(monkeypatch, QUESTION, REWRITE, fail)
    assert seen["question"] == QUESTION and seen["extra_queries"] == []
    assert g.models["rewrite_prompt"] == "rewrite-v1" and g.models["rewrite_model"] is None
    assert "search_query" not in g.models


def test_an_empty_rewrite_adds_no_query(monkeypatch: pytest.MonkeyPatch) -> None:
    g, _, seen = _generate(monkeypatch, QUESTION, REWRITE, lambda _m: "  \n")
    assert seen["extra_queries"] == [] and "search_query" not in g.models


def test_rewrite_v1_reads_one_line_and_caps_it() -> None:
    assert rewrite_v1.parse(f'Search terms: "{TERMS}"\nNote: x') == TERMS
    assert (
        rewrite_v1.parse("\n\nbail, Code of Criminal Procedure")
        == "bail, Code of Criminal Procedure"
    )
    assert rewrite_v1.parse("") == ""
    assert len(rewrite_v1.parse("x" * 1000)) == rewrite_v1.MAX_CHARS


def test_rewrite_v1_never_invents_a_section_number() -> None:
    assert "Never add a section" in rewrite_v1.SYSTEM
    assert rewrite_v1.VERSION == "rewrite-v1"


def test_the_run_file_records_the_rewrite() -> None:
    on = ev.configuration("B2", DEFAULT_PIPELINE, FakeSettings(), StubSupportChecker())
    off = ev.configuration(
        "B2",
        dataclasses.replace(DEFAULT_PIPELINE, rewrite=False),
        FakeSettings(),
        StubSupportChecker(),
    )
    assert on["pipeline"]["rewrite"] is True and on["prompts"]["rewrite"] == "rewrite-v1"
    assert off["pipeline"]["rewrite"] is False and "rewrite" not in off["prompts"]


def test_eval_run_takes_a_rewrite_switch() -> None:
    assert ev.parse_args(["--rewrite", "on"]).rewrite == "on"
    assert ev.parse_args([]).rewrite is None
    with pytest.raises(SystemExit):
        ev.parse_args(["--rewrite", "maybe"])
