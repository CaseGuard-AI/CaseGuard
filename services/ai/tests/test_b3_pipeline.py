"""End-to-end mocked pipeline tests for B2 default parity and B3 + GraphRAG wiring (plan 0093)."""

from __future__ import annotations

import json
import uuid
from contextlib import contextmanager
from typing import Any

from caseguard_ai.gateway.client import ChatResult
from caseguard_ai.research.answer import (
    DEFAULT_PIPELINE,
    PipelineConfig,
    Question,
    generate,
)
from caseguard_ai.retrieval.hybrid import CORPUS, Passage, Retrieval, Scope
from caseguard_ai.trust.support import StubSupportChecker


class _DummyEngine:
    @contextmanager
    def connect(self):
        yield object()


class _SequenceGateway:
    def __init__(self, replies: list[str]) -> None:
        self._replies = list(replies)
        self.calls: list[tuple[str, list[dict[str, str]]]] = []

    def provider_for(self, role, allowed_providers, override=None):
        return object()

    def chat(self, role, messages, allowed_providers, **kwargs):
        self.calls.append((role, messages))
        text = self._replies.pop(0)
        return ChatResult(
            text=text,
            provider_id="stub",
            model="stub-llm",
            latency_ms=10,
            finish_reason="stop",
            usage={"prompt_tokens": 40, "completion_tokens": 30, "total_tokens": 70},
        )


class _DummyEmbedder:
    model_id = "stub/embed"
    revision = "r1"


class _DummyReranker:
    model_id = "stub/rerank"
    revision = "r1"


def _sample_passage(text: str) -> Passage:
    return Passage(
        origin=CORPUS,
        chunk_id=uuid.uuid4(),
        document_id=uuid.uuid4(),
        text=text,
        locator="s. 302",
        section_id="302",
        headnote_only=False,
        third_party=False,
        title="Pakistan Penal Code, 1860",
        kind="statute",
        rerank_score=5.0,
    )


def test_default_pipeline_preserves_b2_parity() -> None:
    assert DEFAULT_PIPELINE.retrieval == "hybrid"
    assert DEFAULT_PIPELINE.rerank is True
    assert DEFAULT_PIPELINE.rewrite is True
    assert DEFAULT_PIPELINE.issue_extraction is False
    assert DEFAULT_PIPELINE.split_retrieval is False
    assert DEFAULT_PIPELINE.evidence_gate is False
    assert DEFAULT_PIPELINE.graph is False
    assert DEFAULT_PIPELINE.label == "hybrid+rerank+rewrite"


def test_b3_gate_insufficient_short_circuits_answer_llm(monkeypatch) -> None:
    p = _sample_passage("Section 378 PPC defines theft in Pakistan.")
    monkeypatch.setattr(
        "caseguard_ai.research.answer.retrieve_split",
        lambda *args, **kwargs: Retrieval(passages=[p]),
    )
    monkeypatch.setattr("caseguard_ai.research.answer.coverage_for", lambda *args, **kwargs: {})

    ie_json = json.dumps(
        {
            "query_type": "direct_statute",
            "total_issues_detected": 1,
            "issues": ["Theft under UK Theft Act 1968"],
            "extracted_entities": {"jurisdictions": ["United Kingdom"]},
            "statute_queries": [{"issue_indices": [0], "query": "UK Theft Act 1968"}],
            "judgment_queries": [],
        }
    )
    gate_json = json.dumps(
        {
            "issue_assessments": [
                {
                    "issue_id": "issue_1",
                    "status": "unsupported",
                    "supporting_passages": [],
                    "basis_or_gap": "Corpus has Pakistani PPC, not UK Theft Act.",
                }
            ],
            "missing_factual_evidence": [],
            "required_clarification": [],
            "rationale": "Foreign law not covered.",
        }
    )
    gw = _SequenceGateway([ie_json, gate_json])
    cfg = PipelineConfig(
        retrieval="hybrid",
        rerank=True,
        rewrite=False,
        issue_extraction=True,
        split_retrieval=True,
        evidence_gate=True,
    )
    q = Question(
        request_id=uuid.uuid4(),
        question="What is theft under UK Theft Act 1968?",
        scope=Scope(uuid.uuid4(), uuid.uuid4()),
    )
    g = generate(
        _DummyEngine(),  # type: ignore[arg-type]
        q,
        gateway=gw,  # type: ignore[arg-type]
        embedder=_DummyEmbedder(),  # type: ignore[arg-type]
        reranker=_DummyReranker(),  # type: ignore[arg-type]
        support_checker=StubSupportChecker(),
        config=cfg,
    )
    # Exactly 2 LLM calls (issue extraction + gate); Answer LLM was NOT called!
    assert len(gw.calls) == 2
    assert g.raw is None
    assert g.reply.answerable is False
    assert g.gate_decision is not None
    assert g.gate_decision.gate_state == "insufficient"
    assert g.gate_decision.execution_outcome == "abstain_insufficient"


def test_b3_partial_only_calls_answer_v3_qualified(monkeypatch) -> None:
    p = _sample_passage("Whoever voluntarily causes hurt shall be punished under PPC.")
    monkeypatch.setattr(
        "caseguard_ai.research.answer.retrieve_split",
        lambda *args, **kwargs: Retrieval(passages=[p]),
    )
    monkeypatch.setattr("caseguard_ai.research.answer.coverage_for", lambda *args, **kwargs: {})

    ie_json = json.dumps(
        {
            "query_type": "incident_scenario",
            "total_issues_detected": 2,
            "issues": ["Criminal hurt in sport", "Civil tort damages"],
            "statute_queries": [{"issue_indices": [0], "query": "voluntarily causing hurt PPC"}],
            "judgment_queries": [{"issue_indices": [0], "query": "sports injury hurt judgment"}],
        }
    )
    gate_json = json.dumps(
        {
            "issue_assessments": [
                {
                    "issue_id": "issue_1",
                    "status": "partial",
                    "supporting_passages": [1],
                    "basis_or_gap": "Severity of hurt missing.",
                },
                {
                    "issue_id": "issue_2",
                    "status": "unsupported",
                    "supporting_passages": [],
                    "basis_or_gap": "No tort precedent retrieved.",
                },
            ],
            "missing_factual_evidence": ["Severity of injury"],
            "required_clarification": ["Was the hurt simple or grievous?"],
            "rationale": "Partial statutory support.",
        }
    )
    ans_text = (
        "ANSWER:\n"
        "Voluntarily causing hurt is punishable under the PPC, subject to injury severity [[p:1]].\n"
        "QUOTES:\n"
        '[p:1] "Whoever voluntarily causes hurt shall be punished under PPC."'
    )
    gw = _SequenceGateway([ie_json, gate_json, ans_text])
    cfg = PipelineConfig(
        retrieval="hybrid",
        rerank=True,
        rewrite=False,
        issue_extraction=True,
        split_retrieval=True,
        evidence_gate=True,
    )
    q = Question(
        request_id=uuid.uuid4(),
        question="A batsman was hit by a deliberate bouncer.",
        scope=Scope(uuid.uuid4(), uuid.uuid4()),
    )
    g = generate(
        _DummyEngine(),  # type: ignore[arg-type]
        q,
        gateway=gw,  # type: ignore[arg-type]
        embedder=_DummyEmbedder(),  # type: ignore[arg-type]
        reranker=_DummyReranker(),  # type: ignore[arg-type]
        support_checker=StubSupportChecker(),
        config=cfg,
    )
    assert len(gw.calls) == 3
    assert g.reply.answerable is True
    assert g.models["prompt"] == "answer-v3"
    assert g.gate_decision is not None
    assert g.gate_decision.gate_state == "partial"
    assert g.gate_decision.execution_outcome == "generate_qualified"
    # Verify answer-v3 user message received qualified mode + clarification.
    user_msg: Any = gw.calls[2][1][-1]["content"]
    assert "Generation Mode: qualified" in user_msg
    assert "Was the hurt simple or grievous?" in user_msg
