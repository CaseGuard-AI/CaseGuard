"""Unit tests for the 5-state issue-level Evidence Quality Gate (plan 0093, Stage 1)."""

from __future__ import annotations

import json
import uuid

import pytest

from caseguard_ai.gateway.client import ChatResult, GatewayError, NoProviderError
from caseguard_ai.research.evidence_gate import (
    assess_evidence,
    issue_passage_coverage,
    legal_tokens,
    parse_and_decide,
)
from caseguard_ai.research.issue_extract import IssueAnalysis, LegalIssue
from caseguard_ai.retrieval.hybrid import Passage


def _passage(
    text: str,
    *,
    title: str = "Pakistan Penal Code, 1860",
    section_id: str | None = "302",
    headnote_only: bool = False,
    score: float = 9.5,
) -> Passage:
    return Passage(
        chunk_id=uuid.uuid4(),
        document_id=uuid.uuid4(),
        origin="corpus",
        text=text,
        locator=None,
        section_id=section_id,
        headnote_only=headnote_only,
        third_party=False,
        title=title,
        kind="statute",
        rerank_score=score,
    )


def _analysis(
    issues: list[tuple[str, str]],
    *,
    truncated: bool = False,
    omitted: tuple[str, ...] = (),
    foreign: bool = False,
    foreign_markers: tuple[str, ...] = (),
) -> IssueAnalysis:
    return IssueAnalysis(
        query_type="incident_scenario",
        total_issues_detected=len(issues) + len(omitted),
        issues=tuple(LegalIssue(id=i, summary=s) for i, s in issues),
        issues_truncated=truncated,
        omitted_issue_summaries=omitted,
        needs_scope_clarification=truncated,
        foreign_jurisdiction_detected=foreign,
        foreign_jurisdiction_markers=foreign_markers,
    )


class _StubGateway:
    def __init__(
        self,
        reply: str | Exception,
        *,
        has_judge: bool = True,
        judge_max_tokens: int | None = None,
    ) -> None:
        self._reply = reply
        self._has_judge = has_judge
        if judge_max_tokens is not None:
            self._settings = type("S", (), {"llm_judge_max_tokens": judge_max_tokens})()
        self.called = False
        self.last_role: str | None = None
        self.last_kwargs: dict[str, object] = {}

    def provider_for(self, role, allowed_providers, override=None):
        if role == "judge" and not self._has_judge:
            raise NoProviderError("judge")
        return object()

    def chat(self, role, messages, allowed_providers, **kwargs):
        self.called = True
        self.last_role = role
        self.last_kwargs = dict(kwargs)
        if isinstance(self._reply, Exception):
            raise self._reply
        return ChatResult(
            text=self._reply,
            provider_id="stub",
            model="stub-judge",
            latency_ms=15,
            finish_reason="stop",
            usage={"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150},
        )


def test_empty_passages_short_circuits_without_llm_call() -> None:
    gw = _StubGateway("{}")
    analysis = _analysis([("issue_1", "Punishment for murder")])
    decision, call_meta = assess_evidence(gw, "Punishment for murder?", analysis, [], None)
    assert gw.called is False
    assert call_meta is None
    assert decision.gate_state == "empty"
    assert decision.execution_outcome == "abstain_empty"
    assert decision.should_generate is False


def test_sufficient_state_requires_all_supported_and_no_clarifications() -> None:
    analysis = _analysis([("issue_1", "Punishment for qatl-i-amd under s.302 PPC")])
    passages = [_passage("Whoever commits qatl-i-amd shall be punished with death as qisas.")]
    raw = json.dumps(
        {
            "issue_assessments": [
                {
                    "issue_id": "issue_1",
                    "status": "supported",
                    "supporting_passages": [1],
                    "basis_or_gap": "Section 302 directly defines qatl-i-amd punishment.",
                }
            ],
            "missing_factual_evidence": [],
            "required_clarification": [],
            "rationale": "Direct statutory match.",
        }
    )
    decision = parse_and_decide(raw, analysis, passages, model="m")
    assert decision.gate_state == "sufficient"
    assert decision.execution_outcome == "generate_standard"
    assert decision.should_generate is True


def test_partial_only_zero_supported_issues_goes_to_partial_qualified() -> None:
    """Explicit requirement: |S| == 0 and |P| >= 1 MUST yield partial / generate_qualified."""
    analysis = _analysis(
        [
            ("issue_1", "Criminal liability for deliberate hurt in sport"),
            ("issue_2", "Civil tort liability for damages"),
            ("issue_3", "Consent defence in sport"),
        ]
    )
    passages = [
        _passage("Whoever voluntarily causes hurt is punishable under PPC."),
        _passage("Act not intended to cause death done by consent in good faith."),
    ]
    raw = json.dumps(
        {
            "issue_assessments": [
                {
                    "issue_id": "issue_1",
                    "status": "partial",
                    "supporting_passages": [1],
                    "basis_or_gap": "Severity of injury and deliberate intent facts are missing.",
                },
                {
                    "issue_id": "issue_2",
                    "status": "unsupported",
                    "supporting_passages": [],
                    "basis_or_gap": "No civil tort precedent retrieved.",
                },
                {
                    "issue_id": "issue_3",
                    "status": "partial",
                    "supporting_passages": [2],
                    "basis_or_gap": "General PPC consent retrieved; no sports-specific judgment.",
                },
            ],
            "missing_factual_evidence": ["Severity of injury", "Evidence of intent"],
            "required_clarification": ["Was the injury simple hurt or grievous hurt?"],
            "rationale": "Partial statutory grounding; facts and sports precedent missing.",
        }
    )
    decision = parse_and_decide(raw, analysis, passages, model="m")
    assert decision.gate_state == "partial"
    assert decision.execution_outcome == "generate_qualified"
    assert len(decision.supported) == 0
    assert len(decision.partial) == 2
    assert len(decision.unsupported) == 1
    assert decision.should_generate is True


def test_required_clarification_or_truncation_downgrades_sufficient_to_partial() -> None:
    analysis = _analysis(
        [("issue_1", "Punishment for hurt")],
        truncated=True,
        omitted=("Disciplinary sports board action",),
    )
    passages = [_passage("Whoever voluntarily causes hurt shall be punished.")]
    raw = json.dumps(
        {
            "issue_assessments": [
                {
                    "issue_id": "issue_1",
                    "status": "supported",
                    "supporting_passages": [1],
                    "basis_or_gap": "Directly covered.",
                }
            ],
            "missing_factual_evidence": [],
            "required_clarification": [],
            "rationale": "Issue 1 supported.",
        }
    )
    decision = parse_and_decide(raw, analysis, passages, model="m")
    assert decision.gate_state == "partial"
    assert decision.execution_outcome == "generate_qualified"
    assert any("Disciplinary sports board action" in c for c in decision.required_clarification)


def test_all_unsupported_even_with_clarification_yields_insufficient() -> None:
    analysis = _analysis([("issue_1", "UK Theft Act 1968 s.1")], foreign=True)
    passages = [_passage("Section 378 PPC defines theft in Pakistan.")]
    raw = json.dumps(
        {
            "issue_assessments": [
                {
                    "issue_id": "issue_1",
                    "status": "unsupported",
                    "supporting_passages": [],
                    "basis_or_gap": "Passages cover Pakistani PPC, not UK Theft Act 1968.",
                }
            ],
            "missing_factual_evidence": [],
            "required_clarification": ["Do you want Pakistani law under PPC instead?"],
            "rationale": "Foreign law unsupported.",
        }
    )
    decision = parse_and_decide(raw, analysis, passages, model="m")
    assert decision.gate_state == "insufficient"
    assert decision.execution_outcome == "abstain_insufficient"
    assert decision.should_generate is False


@pytest.mark.parametrize(
    ("bad_payload", "expected_reason_prefix"),
    [
        ("not json at all", "invalid_json"),
        (json.dumps({"missing": "key"}), "missing_issue_assessments"),
        # Missing issue_2 (silent disappearance forbidden)
        (
            json.dumps(
                {
                    "issue_assessments": [
                        {
                            "issue_id": "issue_1",
                            "status": "supported",
                            "supporting_passages": [1],
                            "basis_or_gap": "ok",
                        }
                    ]
                }
            ),
            "missing_issue_ids:issue_2",
        ),
        # Duplicate issue_1
        (
            json.dumps(
                {
                    "issue_assessments": [
                        {
                            "issue_id": "issue_1",
                            "status": "supported",
                            "supporting_passages": [1],
                            "basis_or_gap": "ok",
                        },
                        {
                            "issue_id": "issue_1",
                            "status": "partial",
                            "supporting_passages": [1],
                            "basis_or_gap": "dup",
                        },
                    ]
                }
            ),
            "duplicate_issue_id:issue_1",
        ),
        # Unknown issue ID
        (
            json.dumps(
                {
                    "issue_assessments": [
                        {
                            "issue_id": "issue_99",
                            "status": "supported",
                            "supporting_passages": [1],
                            "basis_or_gap": "unknown",
                        }
                    ]
                }
            ),
            "unknown_issue_id:issue_99",
        ),
        # Supported with empty passages
        (
            json.dumps(
                {
                    "issue_assessments": [
                        {
                            "issue_id": "issue_1",
                            "status": "supported",
                            "supporting_passages": [],
                            "basis_or_gap": "no passage",
                        },
                        {
                            "issue_id": "issue_2",
                            "status": "unsupported",
                            "supporting_passages": [],
                            "basis_or_gap": "none",
                        },
                    ]
                }
            ),
            "missing_supporting_passages:issue_1",
        ),
        # Out-of-range passage index
        (
            json.dumps(
                {
                    "issue_assessments": [
                        {
                            "issue_id": "issue_1",
                            "status": "supported",
                            "supporting_passages": [5],
                            "basis_or_gap": "bad idx",
                        },
                        {
                            "issue_id": "issue_2",
                            "status": "unsupported",
                            "supporting_passages": [],
                            "basis_or_gap": "none",
                        },
                    ]
                }
            ),
            "out_of_range_passage:issue_1",
        ),
        # Unsupported with non-empty passages
        (
            json.dumps(
                {
                    "issue_assessments": [
                        {
                            "issue_id": "issue_1",
                            "status": "unsupported",
                            "supporting_passages": [1],
                            "basis_or_gap": "contradiction",
                        },
                        {
                            "issue_id": "issue_2",
                            "status": "unsupported",
                            "supporting_passages": [],
                            "basis_or_gap": "none",
                        },
                    ]
                }
            ),
            "unsupported_with_passages:issue_1",
        ),
    ],
)
def test_structural_defects_fail_closed_even_with_high_reranker_score(
    bad_payload: str, expected_reason_prefix: str
) -> None:
    analysis = _analysis([("issue_1", "Issue one"), ("issue_2", "Issue two")])
    passages = [_passage("High-score statutory passage text here.", score=12.5)]
    decision = parse_and_decide(bad_payload, analysis, passages, model="m")
    assert decision.gate_state == "failed"
    assert decision.execution_outcome == "abstain_gate_failed"
    assert decision.should_generate is False
    assert decision.failure_reason is not None
    assert decision.failure_reason.startswith(expected_reason_prefix)


def test_provider_failure_fails_closed_by_default() -> None:
    gw = _StubGateway(GatewayError("nvidia-nim", "504"))
    analysis = _analysis([("issue_1", "Punishment for murder under section 302 PPC")])
    passages = [_passage("Section 302 PPC punishes murder with death.", score=15.0)]
    decision, call_meta = assess_evidence(gw, "Punishment for murder?", analysis, passages, None)
    assert decision.gate_state == "failed"
    assert decision.execution_outcome == "abstain_gate_failed"
    assert decision.should_generate is False
    assert call_meta is not None and call_meta["status"] == "error"


def test_legal_tokens_and_coverage_respect_short_and_headnote_guards() -> None:
    assert "489f" in legal_tokens("Section 489-F PPC dishonestly issuing cheque")
    assert "the" not in legal_tokens("The punishment for murder")
    stub_passage = _passage("Section 489-F cheque dishonour offence", headnote_only=True)
    assert issue_passage_coverage("dishonour of cheque section 489-F PPC", stub_passage) == 0.0
    short_issue_passage = _passage("Section 302 murder punishment text in detail.")
    assert issue_passage_coverage("murder?", short_issue_passage) == 0.0
    assert (
        issue_passage_coverage(
            "punishment for murder section 302",
            _passage("Section 302 provides punishment for murder."),
        )
        >= 0.75
    )


def test_assess_evidence_routes_away_from_short_judge_budget() -> None:
    reply = json.dumps(
        {
            "issue_assessments": [
                {
                    "issue_id": "issue_1",
                    "status": "supported",
                    "supporting_passages": [1],
                    "basis_or_gap": "Section 302 directly defines punishment.",
                }
            ],
            "missing_factual_evidence": [],
            "required_clarification": [],
            "rationale": "Direct statutory match.",
        }
    )
    analysis = _analysis([("issue_1", "Punishment for murder under section 302 PPC")])
    passages = [_passage("Section 302 PPC punishes murder with death.", score=9.0)]

    gw_short = _StubGateway(reply, judge_max_tokens=1024)
    decision_short, meta_short = assess_evidence(
        gw_short, "Section 302 PPC?", analysis, passages, None
    )
    assert decision_short.gate_state == "sufficient"
    assert gw_short.last_role == "generation"
    assert gw_short.last_kwargs.get("max_tokens") is None
    assert meta_short is not None
    assert meta_short["role"] == "generation"
    assert meta_short["max_tokens"] is None

    gw_long = _StubGateway(reply, judge_max_tokens=4096)
    decision_long, meta_long = assess_evidence(
        gw_long, "Section 302 PPC?", analysis, passages, None
    )
    assert decision_long.gate_state == "sufficient"
    assert gw_long.last_role == "judge"
    assert gw_long.last_kwargs.get("max_tokens") is None
    assert meta_long is not None
    assert meta_long["role"] == "judge"
    assert meta_long["max_tokens"] is None
