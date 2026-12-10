"""5-State Issue-Level Evidence Quality Gate with Fail-Closed Safety (plan 0093).

IMPORTANT DISCLOSURE:
This gate performs **model-assisted evidence assessment — NOT independent legal validation**.
Post-generation deterministic citation existence (``trust.existence``), verified Knowledge Graph
status checks (``trust.verify``), and independent local ``mDeBERTa-v3`` NLI remain strictly
separate and cannot be bypassed or overridden by this gate.

Exact 5-state machine:
- ``empty``        -> ``abstain_empty`` (Tier 1 deterministic; Gate LLM & Answer LLM skipped)
- ``sufficient``   -> ``generate_standard`` (every extracted issue supported, no missing facts,
                      no clarification required, not truncated)
- ``partial``      -> ``generate_qualified`` (|S| + |P| >= 1, including partial-only |S| == 0,
                      and at least one partial/unsupported issue, missing fact, clarification,
                      or truncated issue list)
- ``insufficient`` -> ``abstain_insufficient`` (|S| == 0 and |P| == 0; Answer LLM skipped)
- ``failed``       -> ``abstain_gate_failed`` (DEFAULT FAIL-CLOSED on gateway error, timeout,
                      invalid JSON, or any partition/schema violation; ``failed_fallback`` is
                      strictly disabled by default until independently calibrated & validated)
"""

from __future__ import annotations

import hashlib
import inspect
import json
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

from caseguard_ai.gateway.client import GatewayError, ModelGateway, NoProviderError
from caseguard_ai.gateway.providers import ProviderConfig
from caseguard_ai.research.issue_extract import IssueAnalysis, LegalIssue
from caseguard_ai.research.prompts import evidence_gate_v1
from caseguard_ai.retrieval.hybrid import Passage
from caseguard_ai.trust.verify import passage_heading

GateState = Literal["empty", "sufficient", "partial", "insufficient", "failed"]
ExecutionOutcome = Literal[
    "abstain_empty",
    "generate_standard",
    "generate_qualified",
    "abstain_insufficient",
    "abstain_gate_failed",
    "failed_fallback",
]
IssueStatus = Literal["supported", "partial", "unsupported"]

_VALID_STATUSES: frozenset[str] = frozenset({"supported", "partial", "unsupported"})

# General English stopwords excluded during experimental lexical coverage.
# Legal terms (hurt, murder, bail, contract, void, appeal, consent, negligence, etc.) and
# alphanumeric section tokens are intentionally preserved.
_GENERAL_STOPWORDS: frozenset[str] = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "that",
        "this",
        "from",
        "into",
        "have",
        "been",
        "were",
        "what",
        "when",
        "where",
        "which",
        "under",
        "about",
        "against",
        "could",
        "would",
        "should",
        "there",
        "their",
        "thereof",
        "hereby",
        "such",
        "does",
        "did",
        "are",
        "was",
        "has",
        "had",
        "can",
        "may",
        "will",
        "shall",
        "not",
        "but",
        "any",
        "all",
        "some",
        "one",
        "two",
        "who",
        "whom",
        "whose",
        "how",
        "why",
    }
)

_LEGAL_TOKEN_RE = re.compile(r"\b\d+[a-z]?\b|\b[a-z][a-z0-9]{1,}\b")
_HYPHEN_SEC_RE = re.compile(r"\b(\d+)\s*-\s*([a-z])\b")
MIN_ISSUE_TOKENS = 3
MIN_PASSAGE_CHARS = 12


def prompt_sha256() -> str:
    return hashlib.sha256(inspect.getsource(evidence_gate_v1).encode("utf-8")).hexdigest()


def legal_tokens(text: str) -> set[str]:
    """NFKC-normalized lowercase token set preserving legal vocabulary & section numbers."""
    norm = unicodedata.normalize("NFKC", text).lower()
    norm = _HYPHEN_SEC_RE.sub(r"\1\2", norm)
    return {tok for tok in _LEGAL_TOKEN_RE.findall(norm) if tok not in _GENERAL_STOPWORDS}


def issue_passage_coverage(issue_text: str, passage: Passage) -> float:
    """Query-coverage recall ``|T(issue) ∩ T(passage)| / |T(issue)|`` with short/stub guards."""
    if passage.headnote_only:
        return 0.0
    if len(passage.text.strip()) < MIN_PASSAGE_CHARS:
        return 0.0
    i_toks = legal_tokens(issue_text)
    if len(i_toks) < MIN_ISSUE_TOKENS:
        return 0.0
    p_toks = legal_tokens(f"{passage.title or ''} {passage.section_id or ''} {passage.text}")
    if not p_toks:
        return 0.0
    return len(i_toks & p_toks) / len(i_toks)


@dataclass(frozen=True)
class IssueAssessment:
    issue_id: str
    issue_summary: str
    status: IssueStatus
    supporting_passages: tuple[int, ...]
    basis_or_gap: str


@dataclass(frozen=True)
class GateDecision:
    gate_state: GateState
    execution_outcome: ExecutionOutcome
    assessments: tuple[IssueAssessment, ...]
    missing_factual_evidence: tuple[str, ...]
    required_clarification: tuple[str, ...]
    rationale: str
    failure_reason: str | None = None
    model_assisted_only: bool = True
    model: str | None = None
    prompt_version: str = evidence_gate_v1.VERSION

    @property
    def should_generate(self) -> bool:
        return self.execution_outcome in {
            "generate_standard",
            "generate_qualified",
            "failed_fallback",
        }

    @property
    def supported(self) -> tuple[IssueAssessment, ...]:
        return tuple(a for a in self.assessments if a.status == "supported")

    @property
    def partial(self) -> tuple[IssueAssessment, ...]:
        return tuple(a for a in self.assessments if a.status == "partial")

    @property
    def unsupported(self) -> tuple[IssueAssessment, ...]:
        return tuple(a for a in self.assessments if a.status == "unsupported")

    def trace(self) -> dict[str, Any]:
        return {
            "prompt": self.prompt_version,
            "model": self.model,
            "model_assisted_only": self.model_assisted_only,
            "gate_state": self.gate_state,
            "execution_outcome": self.execution_outcome,
            "supported_issue_ids": [a.issue_id for a in self.supported],
            "partial_issue_ids": [a.issue_id for a in self.partial],
            "unsupported_issue_ids": [a.issue_id for a in self.unsupported],
            "missing_evidence_count": len(self.missing_factual_evidence),
            "clarification_count": len(self.required_clarification),
            "failure_reason": self.failure_reason,
        }


def _extract_json_object(raw: str) -> dict[str, Any] | None:
    text = raw.strip()
    if not text:
        return None
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.I)
        text = re.sub(r"\s*```$", "", text)
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        pass
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        parsed = json.loads(text[start : end + 1])
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        return None


def _clean_list(raw: Any, *, max_items: int = 6, max_len: int = 240) -> tuple[str, ...]:
    if not isinstance(raw, list):
        return ()
    out: list[str] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, str):
            continue
        s = " ".join(item.replace("\x00", "").split()).strip()[:max_len]
        if s and s.lower() not in seen:
            seen.add(s.lower())
            out.append(s)
        if len(out) >= max_items:
            break
    return tuple(out)


def _truncation_clarifications(analysis: IssueAnalysis) -> tuple[str, ...]:
    if not analysis.issues_truncated:
        return ()
    if analysis.omitted_issue_summaries:
        omitted = "; ".join(analysis.omitted_issue_summaries[:4])
        return (
            f"Your question raised {analysis.total_issues_detected} legal issues; this response "
            f"covers the top {len(analysis.issues)}. Would you also like a separate follow-up on: "
            f"{omitted}?",
        )
    return (
        f"Your question raised {analysis.total_issues_detected} legal issues; this response "
        f"covers the top {len(analysis.issues)}. Please clarify which additional issues to examine.",
    )


def _failed_decision(
    analysis: IssueAnalysis,
    passages: Sequence[Passage],
    *,
    reason: str,
    model: str | None,
    allow_uncalibrated_gate_fallback: bool,
    uncalibrated_coverage_threshold: float | None,
) -> GateDecision:
    """Default FAIL-CLOSED handler on gate error/malformed output.

    A high reranker score alone NEVER authorizes generation. ``failed_fallback`` is strictly
    disabled unless ``allow_uncalibrated_gate_fallback=True`` AND an explicit threshold is passed
    in a dedicated calibration experiment.
    """
    if not allow_uncalibrated_gate_fallback or uncalibrated_coverage_threshold is None:
        return GateDecision(
            gate_state="failed",
            execution_outcome="abstain_gate_failed",
            assessments=tuple(
                IssueAssessment(
                    issue_id=i.id,
                    issue_summary=i.summary,
                    status="unsupported",
                    supporting_passages=(),
                    basis_or_gap=f"automated evidence gate failed ({reason})",
                )
                for i in analysis.issues
            ),
            missing_factual_evidence=(),
            required_clarification=_truncation_clarifications(analysis),
            rationale=f"Evidence gate failed ({reason}); failing closed.",
            failure_reason=reason,
            model=model,
        )

    # Experimental deterministic fallback (disabled by default until calibrated).
    if not passages or not any(not p.headnote_only for p in passages):
        return _failed_decision(
            analysis,
            passages,
            reason=f"{reason}:no_substantive_passage",
            model=model,
            allow_uncalibrated_gate_fallback=False,
            uncalibrated_coverage_threshold=None,
        )

    if analysis.foreign_jurisdiction_detected:
        corpus_blob = " ".join(p.text.lower() for p in passages if not p.headnote_only)
        if not any(m.lower() in corpus_blob for m in analysis.foreign_jurisdiction_markers):
            return _failed_decision(
                analysis,
                passages,
                reason=f"{reason}:foreign_jurisdiction_guard",
                model=model,
                allow_uncalibrated_gate_fallback=False,
                uncalibrated_coverage_threshold=None,
            )

    assessments: list[IssueAssessment] = []
    any_supported = False
    for issue in analysis.issues:
        matched_nums = [
            idx
            for idx, p in enumerate(passages, start=1)
            if issue_passage_coverage(issue.summary, p) >= uncalibrated_coverage_threshold
        ]
        if matched_nums:
            any_supported = True
            assessments.append(
                IssueAssessment(
                    issue_id=issue.id,
                    issue_summary=issue.summary,
                    status="partial",
                    supporting_passages=tuple(matched_nums),
                    basis_or_gap="deterministic lexical fallback only (gate model failed)",
                )
            )
        else:
            assessments.append(
                IssueAssessment(
                    issue_id=issue.id,
                    issue_summary=issue.summary,
                    status="unsupported",
                    supporting_passages=(),
                    basis_or_gap="no non-headnote passage met lexical coverage threshold",
                )
            )

    if not any_supported:
        return _failed_decision(
            analysis,
            passages,
            reason=f"{reason}:zero_det_coverage",
            model=model,
            allow_uncalibrated_gate_fallback=False,
            uncalibrated_coverage_threshold=None,
        )

    return GateDecision(
        gate_state="failed",
        execution_outcome="failed_fallback",
        assessments=tuple(assessments),
        missing_factual_evidence=(),
        required_clarification=_truncation_clarifications(analysis),
        rationale=f"Evidence gate failed ({reason}); experimental deterministic fallback active.",
        failure_reason=reason,
        model=model,
    )


def parse_and_decide(
    raw: str,
    analysis: IssueAnalysis,
    passages: Sequence[Passage],
    *,
    model: str | None = None,
    allow_uncalibrated_gate_fallback: bool = False,
    uncalibrated_coverage_threshold: float | None = None,
) -> GateDecision:
    """Strictly validate Gate JSON against ``analysis.issues`` and compute exact 5-state decision."""
    if not passages:
        return GateDecision(
            gate_state="empty",
            execution_outcome="abstain_empty",
            assessments=(),
            missing_factual_evidence=(),
            required_clarification=(),
            rationale="No passages retrieved.",
            model=None,
        )

    data = _extract_json_object(raw)
    if data is None:
        return _failed_decision(
            analysis,
            passages,
            reason="invalid_json",
            model=model,
            allow_uncalibrated_gate_fallback=allow_uncalibrated_gate_fallback,
            uncalibrated_coverage_threshold=uncalibrated_coverage_threshold,
        )

    raw_assessments = data.get("issue_assessments")
    if not isinstance(raw_assessments, list):
        return _failed_decision(
            analysis,
            passages,
            reason="missing_issue_assessments",
            model=model,
            allow_uncalibrated_gate_fallback=allow_uncalibrated_gate_fallback,
            uncalibrated_coverage_threshold=uncalibrated_coverage_threshold,
        )

    issue_map: dict[str, LegalIssue] = {i.id: i for i in analysis.issues}
    expected_ids = set(issue_map)
    valid_passage_nums = set(range(1, len(passages) + 1))

    seen_ids: set[str] = set()
    parsed_by_id: dict[str, IssueAssessment] = {}
    for entry in raw_assessments:
        if not isinstance(entry, dict):
            return _failed_decision(
                analysis,
                passages,
                reason="non_object_assessment",
                model=model,
                allow_uncalibrated_gate_fallback=allow_uncalibrated_gate_fallback,
                uncalibrated_coverage_threshold=uncalibrated_coverage_threshold,
            )
        issue_id = entry.get("issue_id")
        if not isinstance(issue_id, str) or issue_id not in expected_ids:
            return _failed_decision(
                analysis,
                passages,
                reason=f"unknown_issue_id:{issue_id}",
                model=model,
                allow_uncalibrated_gate_fallback=allow_uncalibrated_gate_fallback,
                uncalibrated_coverage_threshold=uncalibrated_coverage_threshold,
            )
        if issue_id in seen_ids:
            return _failed_decision(
                analysis,
                passages,
                reason=f"duplicate_issue_id:{issue_id}",
                model=model,
                allow_uncalibrated_gate_fallback=allow_uncalibrated_gate_fallback,
                uncalibrated_coverage_threshold=uncalibrated_coverage_threshold,
            )
        seen_ids.add(issue_id)

        status = entry.get("status")
        if not isinstance(status, str) or status not in _VALID_STATUSES:
            return _failed_decision(
                analysis,
                passages,
                reason=f"invalid_status:{issue_id}",
                model=model,
                allow_uncalibrated_gate_fallback=allow_uncalibrated_gate_fallback,
                uncalibrated_coverage_threshold=uncalibrated_coverage_threshold,
            )

        sp_raw = entry.get("supporting_passages")
        if not isinstance(sp_raw, list) or not all(
            isinstance(n, int) and not isinstance(n, bool) for n in sp_raw
        ):
            return _failed_decision(
                analysis,
                passages,
                reason=f"invalid_passages_field:{issue_id}",
                model=model,
                allow_uncalibrated_gate_fallback=allow_uncalibrated_gate_fallback,
                uncalibrated_coverage_threshold=uncalibrated_coverage_threshold,
            )
        sp_unique = tuple(dict.fromkeys(sp_raw))
        if any(n not in valid_passage_nums for n in sp_unique):
            return _failed_decision(
                analysis,
                passages,
                reason=f"out_of_range_passage:{issue_id}",
                model=model,
                allow_uncalibrated_gate_fallback=allow_uncalibrated_gate_fallback,
                uncalibrated_coverage_threshold=uncalibrated_coverage_threshold,
            )
        if status in {"supported", "partial"} and not sp_unique:
            return _failed_decision(
                analysis,
                passages,
                reason=f"missing_supporting_passages:{issue_id}",
                model=model,
                allow_uncalibrated_gate_fallback=allow_uncalibrated_gate_fallback,
                uncalibrated_coverage_threshold=uncalibrated_coverage_threshold,
            )
        if status == "unsupported" and sp_unique:
            return _failed_decision(
                analysis,
                passages,
                reason=f"unsupported_with_passages:{issue_id}",
                model=model,
                allow_uncalibrated_gate_fallback=allow_uncalibrated_gate_fallback,
                uncalibrated_coverage_threshold=uncalibrated_coverage_threshold,
            )

        basis = entry.get("basis_or_gap")
        basis_clean = " ".join(basis.split()).strip()[:260] if isinstance(basis, str) else ""
        parsed_by_id[issue_id] = IssueAssessment(
            issue_id=issue_id,
            issue_summary=issue_map[issue_id].summary,
            status=status,  # type: ignore[arg-type]
            supporting_passages=sp_unique,
            basis_or_gap=basis_clean,
        )

    # Strict bijective partition check: zero missing issues allowed.
    if seen_ids != expected_ids:
        missing = sorted(expected_ids - seen_ids)
        return _failed_decision(
            analysis,
            passages,
            reason=f"missing_issue_ids:{','.join(missing)}",
            model=model,
            allow_uncalibrated_gate_fallback=allow_uncalibrated_gate_fallback,
            uncalibrated_coverage_threshold=uncalibrated_coverage_threshold,
        )

    ordered_assessments = tuple(parsed_by_id[i.id] for i in analysis.issues)
    missing_evidence = _clean_list(data.get("missing_factual_evidence"))
    model_clarifications = _clean_list(data.get("required_clarification"))
    effective_clarifications = tuple(
        dict.fromkeys((*model_clarifications, *_truncation_clarifications(analysis)))
    )
    rationale_raw = data.get("rationale")
    rationale = (
        " ".join(rationale_raw.split()).strip()[:300]
        if isinstance(rationale_raw, str) and rationale_raw.strip()
        else "Model-assisted evidence assessment completed."
    )

    n_supported = sum(1 for a in ordered_assessments if a.status == "supported")
    n_partial = sum(1 for a in ordered_assessments if a.status == "partial")
    n_unsupported = sum(1 for a in ordered_assessments if a.status == "unsupported")

    # Deterministic 5-state transition rules.
    if n_supported == 0 and n_partial == 0:
        return GateDecision(
            gate_state="insufficient",
            execution_outcome="abstain_insufficient",
            assessments=ordered_assessments,
            missing_factual_evidence=missing_evidence,
            required_clarification=effective_clarifications,
            rationale=rationale,
            model=model,
        )

    if (
        n_supported == len(ordered_assessments)
        and n_partial == 0
        and n_unsupported == 0
        and not missing_evidence
        and not effective_clarifications
        and not analysis.issues_truncated
    ):
        return GateDecision(
            gate_state="sufficient",
            execution_outcome="generate_standard",
            assessments=ordered_assessments,
            missing_factual_evidence=(),
            required_clarification=(),
            rationale=rationale,
            model=model,
        )

    # Covers partial-only (n_supported == 0, n_partial >= 1), mixed S+P/U, missing facts,
    # required clarifications, and truncated issue lists.
    return GateDecision(
        gate_state="partial",
        execution_outcome="generate_qualified",
        assessments=ordered_assessments,
        missing_factual_evidence=missing_evidence,
        required_clarification=effective_clarifications,
        rationale=rationale,
        model=model,
    )


def assess_evidence(
    gateway: ModelGateway,
    question: str,
    analysis: IssueAnalysis,
    passages: Sequence[Passage],
    allowed_providers: list[str] | None,
    *,
    override: ProviderConfig | None = None,
    max_tokens: int | None = None,
    allow_uncalibrated_gate_fallback: bool = False,
    uncalibrated_coverage_threshold: float | None = None,
) -> tuple[GateDecision, dict[str, Any] | None]:
    """Run Tier 1 empty check + Tier 2 model-assisted issue-level gate.

    Uses ``max_tokens=None`` by default so ``ModelGateway.chat`` enables automatic budget retry
    for reasoning models (e.g., Nemotron-3.5). Prefers the ``judge`` role when its configured
    budget is adequate (>= 4096), otherwise uses ``generation`` (never widening
    ``allowed_providers``, SEC-11).
    """
    if not passages:
        return (
            GateDecision(
                gate_state="empty",
                execution_outcome="abstain_empty",
                assessments=(),
                missing_factual_evidence=(),
                required_clarification=(),
                rationale="No passages retrieved.",
                model=None,
            ),
            None,
        )

    role: Literal["judge", "generation"] = "judge"
    try:
        gateway.provider_for("judge", allowed_providers)
        judge_budget = getattr(getattr(gateway, "_settings", None), "llm_judge_max_tokens", 4096)
        if max_tokens is None and isinstance(judge_budget, int) and judge_budget < 4096:
            role = "generation"
    except NoProviderError:
        role = "generation"

    call_meta: dict[str, Any] = {
        "stage": "evidence_gate",
        "role": role,
        "prompt_version": evidence_gate_v1.VERSION,
        "prompt_sha256": prompt_sha256(),
        "temperature": 0.0,
        "max_tokens": max_tokens,
        "retry_count": 0,
        "cache_hit": False,
    }
    numbered_passages = [(passage_heading(p), p.text) for p in passages]
    issues_payload = [(i.id, i.summary) for i in analysis.issues]
    try:
        result = gateway.chat(
            role,
            [
                {"role": "system", "content": evidence_gate_v1.SYSTEM},
                {
                    "role": "user",
                    "content": evidence_gate_v1.user_message(
                        question,
                        issues_payload,
                        numbered_passages,
                        foreign_jurisdiction_detected=analysis.foreign_jurisdiction_detected,
                    ),
                },
            ],
            allowed_providers,
            override=override if role == "generation" else None,
            max_tokens=max_tokens,
            temperature=0.0,
        )
    except (GatewayError, NoProviderError) as exc:
        provider_id = exc.provider_id if isinstance(exc, GatewayError) else None
        reason = exc.reason if isinstance(exc, GatewayError) else "no_provider"
        call_meta |= {
            "provider": provider_id,
            "model_id": None,
            "status": "error",
            "error_type": type(exc).__name__,
            "error_message_redacted": reason,
        }
        return (
            _failed_decision(
                analysis,
                passages,
                reason=f"provider_error:{type(exc).__name__}",
                model=None,
                allow_uncalibrated_gate_fallback=allow_uncalibrated_gate_fallback,
                uncalibrated_coverage_threshold=uncalibrated_coverage_threshold,
            ),
            call_meta,
        )

    usage = result.usage or {}
    call_meta |= {
        "provider": result.provider_id,
        "model_id": result.model,
        "latency_ms": result.latency_ms,
        "status": "ok",
        "finish_reason": result.finish_reason,
        "prompt_tokens": usage.get("prompt_tokens"),
        "completion_tokens": usage.get("completion_tokens"),
        "total_tokens": usage.get("total_tokens"),
    }
    decision = parse_and_decide(
        result.text,
        analysis,
        passages,
        model=result.model,
        allow_uncalibrated_gate_fallback=allow_uncalibrated_gate_fallback,
        uncalibrated_coverage_threshold=uncalibrated_coverage_threshold,
    )
    return decision, call_meta
