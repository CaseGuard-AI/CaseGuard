"""Unit tests for safe legal issue extraction (plan 0093, Stage 1)."""

from __future__ import annotations

import json

from caseguard_ai.gateway.client import ChatResult, GatewayError
from caseguard_ai.research.issue_extract import (
    MAX_ACTIVE_ISSUES,
    extract_issues,
    parse_issue_analysis,
)


class _StubGateway:
    def __init__(self, reply: str | Exception) -> None:
        self._reply = reply
        self.last_role: str | None = None
        self.last_kwargs: dict[str, object] = {}

    def chat(self, role, messages, allowed_providers, **kwargs):
        self.last_role = role
        self.last_kwargs = dict(kwargs)
        if isinstance(self._reply, Exception):
            raise self._reply
        return ChatResult(
            text=self._reply,
            provider_id="stub",
            model="stub-model",
            latency_ms=12,
            finish_reason="stop",
            usage={"prompt_tokens": 50, "completion_tokens": 40, "total_tokens": 90},
        )


def test_parse_incident_scenario_stable_ids_and_queries() -> None:
    raw = json.dumps(
        {
            "query_type": "incident_scenario",
            "total_issues_detected": 3,
            "issues": [
                "Criminal liability for deliberate hurt in sport",
                "Consent defence in sporting activity",
                "Registration of FIR or criminal complaint",
            ],
            "issues_truncated": False,
            "omitted_issue_summaries": [],
            "needs_scope_clarification": False,
            "extracted_entities": {
                "statutes": ["Pakistan Penal Code", "Code of Criminal Procedure"],
                "sections": [],
                "jurisdictions": ["Pakistan"],
                "legal_concepts": ["hurt", "assault", "consent"],
            },
            "statute_queries": [
                {"issue_indices": [0, 1], "query": "voluntarily causing hurt consent sport PPC"},
                {"issue_indices": [2], "query": "FIR registration cognizable offence CrPC"},
            ],
            "judgment_queries": [
                {"issue_indices": [0], "query": "deliberate injury sports assault judgment"},
            ],
        }
    )
    analysis = parse_issue_analysis(
        raw,
        "A batsman was hit by a deliberate bouncer. What legal proceedings apply?",
        model="m1",
    )
    assert analysis.query_type == "incident_scenario"
    assert [i.id for i in analysis.issues] == ["issue_1", "issue_2", "issue_3"]
    assert analysis.issues_truncated is False
    assert analysis.needs_scope_clarification is False
    assert analysis.extracted_entities.statutes == ("PPC", "CrPC")
    assert [q.id for q in analysis.statute_queries] == ["sq_1", "sq_2"]
    assert analysis.statute_queries[0].issue_ids == ("issue_1", "issue_2")
    assert [q.id for q in analysis.judgment_queries] == ["jq_1"]
    assert analysis.extraction_failed is False


def test_more_than_four_issues_never_silently_truncated() -> None:
    raw = json.dumps(
        {
            "query_type": "incident_scenario",
            "total_issues_detected": 6,
            "issues": [
                "Issue A",
                "Issue B",
                "Issue C",
                "Issue D",
                "Issue E",
                "Issue F",
            ],
            "issues_truncated": False,  # even if model forgot to set True, parser must enforce it
            "omitted_issue_summaries": [],
            "needs_scope_clarification": False,
            "extracted_entities": {"statutes": [], "sections": [], "jurisdictions": ["Pakistan"]},
            "statute_queries": [],
            "judgment_queries": [],
        }
    )
    analysis = parse_issue_analysis(raw, "Complex six-issue legal dispute")
    assert len(analysis.issues) == MAX_ACTIVE_ISSUES == 4
    assert [i.id for i in analysis.issues] == ["issue_1", "issue_2", "issue_3", "issue_4"]
    assert analysis.total_issues_detected == 6
    assert analysis.issues_truncated is True
    assert analysis.needs_scope_clarification is True
    assert analysis.omitted_issue_summaries == ("Issue E", "Issue F")


def test_hallucinated_section_numbers_stripped_and_kept_when_user_named() -> None:
    raw = json.dumps(
        {
            "query_type": "direct_statute",
            "total_issues_detected": 1,
            "issues": ["Punishment for qatl-i-amd"],
            "extracted_entities": {
                "statutes": ["Pakistan Penal Code", "Imaginary Sports Act"],
                "sections": ["302", "337-F"],
                "jurisdictions": ["Pakistan"],
                "legal_concepts": ["qatl-i-amd"],
            },
            "statute_queries": [
                {
                    "issue_indices": [0],
                    "query": "section 302 and section 337-F Pakistan Penal Code punishment",
                }
            ],
            "judgment_queries": [],
        }
    )
    analysis = parse_issue_analysis(raw, "What is the punishment under section 302 PPC?")
    assert analysis.extracted_entities.sections == ("302",)
    assert analysis.extracted_entities.statutes == ("PPC",)
    assert analysis.extracted_entities.unverified_statutes == ("Imaginary Sports Act",)
    assert "302" in analysis.statute_queries[0].query
    assert "337" not in analysis.statute_queries[0].query
    assert any("stripped_hallucinated_section" in w for w in analysis.validation_warnings)
    assert any("dropped_hallucinated_entity_section" in w for w in analysis.validation_warnings)


def test_foreign_jurisdiction_detected() -> None:
    raw = json.dumps(
        {
            "query_type": "direct_statute",
            "total_issues_detected": 1,
            "issues": ["Dishonest appropriation under UK Theft Act 1968"],
            "extracted_entities": {
                "statutes": ["Theft Act 1968"],
                "sections": ["1"],
                "jurisdictions": ["United Kingdom"],
                "legal_concepts": ["theft"],
            },
            "statute_queries": [],
            "judgment_queries": [],
        }
    )
    analysis = parse_issue_analysis(raw, "Under the UK Theft Act 1968 s. 1, what is theft?")
    assert analysis.foreign_jurisdiction_detected is True
    assert analysis.foreign_jurisdiction_markers


def test_extract_issues_gateway_error_falls_back_cleanly() -> None:
    gw = _StubGateway(GatewayError("nvidia-nim", "timeout"))
    analysis, call_meta = extract_issues(gw, "What is bail?", ["nvidia-nim"])
    assert analysis.extraction_failed is True
    assert [i.id for i in analysis.issues] == ["issue_1"]
    assert call_meta["status"] == "error"
    assert call_meta["error_type"] == "GatewayError"


def test_extract_issues_leaves_max_tokens_none_for_gateway_retry() -> None:
    reply = json.dumps(
        {
            "query_type": "direct_statute",
            "total_issues_detected": 1,
            "issues": ["Punishment for murder under section 302 PPC"],
            "statute_queries": [{"issue_indices": [0], "query": "section 302 PPC"}],
            "judgment_queries": [],
        }
    )
    gw = _StubGateway(reply)
    analysis, call_meta = extract_issues(gw, "What is section 302 PPC?", None)
    assert not analysis.extraction_failed
    assert gw.last_role == "generation"
    assert gw.last_kwargs.get("max_tokens") is None
    assert call_meta["max_tokens"] is None
