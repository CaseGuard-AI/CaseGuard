"""Structured legal issue extraction with safe limit handling and validation (plan 0093).

Never silently truncates complex questions: if more than ``MAX_ACTIVE_ISSUES`` (4) issues are
detected, active assessment keeps the top 4 with stable IDs (``issue_1``..``issue_4``), records
``issues_truncated=True``, preserves ``omitted_issue_summaries``, and sets
``needs_scope_clarification=True`` so the Evidence Quality Gate surfaces the omitted issues.

Separately validates statutes, sections (stripping any section number not present in the user's
question so extraction cannot hallucinate citations into lexical search), jurisdictions (detecting
non-Pakistani scope), and legal concepts.
"""

from __future__ import annotations

import hashlib
import inspect
import json
import re
from dataclasses import dataclass, field
from typing import Any, Literal

from caseguard_ai.gateway.client import GatewayError, ModelGateway
from caseguard_ai.gateway.providers import ProviderConfig
from caseguard_ai.research.prompts import issue_extract_v1

QueryType = Literal["direct_statute", "incident_scenario", "procedural_or_precedent"]

MAX_ACTIVE_ISSUES = 4
MAX_STATUTE_QUERIES = 3
MAX_JUDGMENT_QUERIES = 2
MAX_LEGAL_CONCEPTS = 10
MAX_QUERY_CHARS = 300

_VALID_QUERY_TYPES: frozenset[str] = frozenset(
    {"direct_statute", "incident_scenario", "procedural_or_precedent"}
)

# Canonical act aliases known to the Pakistani seed corpus (kept in sync with eval/run.py).
_KNOWN_STATUTE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("PPC", re.compile(r"\b(?:pakistan\s+penal\s+code|p\.?\s?p\.?\s?c\.?)\b", re.I)),
    ("CrPC", re.compile(r"\b(?:code\s+of\s+criminal\s+procedure|cr\.?\s?p\.?\s?c\.?)\b", re.I)),
    ("CPC", re.compile(r"\b(?:code\s+of\s+civil\s+procedure|c\.?\s?p\.?\s?c\.?)\b", re.I)),
    ("CA", re.compile(r"\b(?:pakistan\s+)?contract\s+act\b", re.I)),
    ("SRA", re.compile(r"\bspecific\s+relief\s+act\b", re.I)),
    ("LA", re.compile(r"\blimitation\s+act\b", re.I)),
    ("QSO", re.compile(r"\b(?:qanun-?\s?e-?\s?shahadat|q\.?\s?s\.?\s?o\.?)\b", re.I)),
    (
        "Constitution",
        re.compile(r"\bconstitution\s+of\s+(?:the\s+islamic\s+republic\s+of\s+)?pakistan\b", re.I),
    ),
    ("PTLA", re.compile(r"\bprofessions?\s+tax\s+limitation\s+act\b", re.I)),
    ("FRDLA", re.compile(r"\bfiscal\s+responsibility\s+and\s+debt\s+limitation\s+act\b", re.I)),
)

# Explicit non-Pakistani jurisdictions / foreign statutory markers.
_FOREIGN_JURISDICTION_RE = re.compile(
    r"\b(?:"
    r"united\s+kingdom|u\.?k\.?|england\s+and\s+wales|english\s+law|british\s+law|"
    r"theft\s+act\s+1968|senior\s+courts\s+act\s+1981|offences\s+against\s+the\s+person\s+act|"
    r"india|indian\s+penal\s+code|bharatiya\s+nyaya\s+sanhita|bharatiya\s+nagarik\s+suraksha|"
    r"united\s+states|u\.?s\.?\s+(?:federal|supreme|code|constitution|law)|"
    r"australia|australian\s+law|canadian\s+law|canada|"
    r"european\s+union|eu\s+gdpr|gdpr"
    r")\b",
    re.I,
)

# Matches explicit section/article/order references like "section 302", "s. 489-F", "u/s 34", "art. 199".
_SECTION_REF_RE = re.compile(
    r"\b(?P<kw>sections?|ss?\.|u/s\.?|art(?:icle)?s?\.?|order)\s*(?P<num>\d{1,4}(?:\s*-?\s*[A-Z](?![a-z]))?)\b",
    re.I,
)
_BARE_SECTION_NUM_RE = re.compile(r"\b(\d{1,4}(?:\s*-?\s*[A-Z](?![a-z]))?)\b")


def prompt_sha256() -> str:
    return hashlib.sha256(inspect.getsource(issue_extract_v1).encode("utf-8")).hexdigest()


def normalize_section_token(raw: str) -> str:
    return re.sub(r"[\s\-]", "", raw.strip()).upper()


def _extract_json_object(raw: str) -> dict[str, Any] | None:
    text = raw.strip()
    if not text:
        return None
    # Strip optional fenced code block around JSON.
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.I)
        text = re.sub(r"\s*```$", "", text)
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        pass
    # Fallback: locate first balanced JSON object.
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        parsed = json.loads(text[start : end + 1])
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        return None


def _clean_str(val: Any, max_len: int = MAX_QUERY_CHARS) -> str:
    if not isinstance(val, str):
        return ""
    cleaned = " ".join(val.replace("\x00", "").split()).strip()
    return cleaned[:max_len]


def _user_section_tokens(question: str) -> set[str]:
    tokens = {normalize_section_token(m.group("num")) for m in _SECTION_REF_RE.finditer(question)}
    tokens |= {normalize_section_token(m.group(1)) for m in _BARE_SECTION_NUM_RE.finditer(question)}
    return tokens


def _strip_hallucinated_sections(
    query: str,
    allowed_tokens: set[str],
    warnings: list[str],
) -> str:
    """Remove any explicit section/article reference whose number did not appear in the user's question."""

    def _replace(match: re.Match[str]) -> str:
        tok = normalize_section_token(match.group("num"))
        if tok in allowed_tokens:
            return match.group(0)
        warnings.append(f"stripped_hallucinated_section:{match.group(0)}")
        return ""

    cleaned = _SECTION_REF_RE.sub(_replace, query)
    return " ".join(cleaned.split()).strip(" ,;:-")


def detect_foreign_jurisdiction(
    question: str, extracted_jurisdictions: list[str]
) -> tuple[bool, list[str]]:
    hits: list[str] = []
    for m in _FOREIGN_JURISDICTION_RE.finditer(question):
        phrase = " ".join(m.group(0).split())
        if phrase.lower() not in {h.lower() for h in hits}:
            hits.append(phrase)
    for j in extracted_jurisdictions:
        jl = j.lower()
        if "pakistan" in jl or jl in {
            "pk",
            "federal",
            "sindh",
            "punjab",
            "kpk",
            "balochistan",
            "islamabad",
        }:
            continue
        if _FOREIGN_JURISDICTION_RE.search(j) or jl:
            if j.lower() not in {h.lower() for h in hits}:
                hits.append(j)
    return bool(hits), hits


@dataclass(frozen=True)
class LegalIssue:
    id: str  # stable identifier: "issue_1", "issue_2", ...
    summary: str


@dataclass(frozen=True)
class RetrievalQuery:
    id: str  # stable identifier: "sq_1".."sq_3" or "jq_1".."jq_2"
    issue_ids: tuple[str, ...]
    query: str


@dataclass(frozen=True)
class ExtractedEntities:
    statutes: tuple[str, ...] = ()
    unverified_statutes: tuple[str, ...] = ()
    sections: tuple[str, ...] = ()
    jurisdictions: tuple[str, ...] = ()
    legal_concepts: tuple[str, ...] = ()


@dataclass(frozen=True)
class IssueAnalysis:
    query_type: QueryType
    total_issues_detected: int
    issues: tuple[LegalIssue, ...]
    issues_truncated: bool = False
    omitted_issue_summaries: tuple[str, ...] = ()
    needs_scope_clarification: bool = False
    extracted_entities: ExtractedEntities = field(default_factory=ExtractedEntities)
    statute_queries: tuple[RetrievalQuery, ...] = ()
    judgment_queries: tuple[RetrievalQuery, ...] = ()
    foreign_jurisdiction_detected: bool = False
    foreign_jurisdiction_markers: tuple[str, ...] = ()
    validation_warnings: tuple[str, ...] = ()
    extraction_failed: bool = False
    model: str | None = None
    prompt_version: str = issue_extract_v1.VERSION

    def trace(self) -> dict[str, Any]:
        """Non-PII trace metadata suitable for ai.answer_traces.models."""
        return {
            "prompt": self.prompt_version,
            "model": self.model,
            "query_type": self.query_type,
            "total_issues_detected": self.total_issues_detected,
            "active_issue_ids": [i.id for i in self.issues],
            "issues_truncated": self.issues_truncated,
            "omitted_count": len(self.omitted_issue_summaries),
            "needs_scope_clarification": self.needs_scope_clarification,
            "statute_query_count": len(self.statute_queries),
            "judgment_query_count": len(self.judgment_queries),
            "foreign_jurisdiction_detected": self.foreign_jurisdiction_detected,
            "validation_warnings": list(self.validation_warnings),
            "extraction_failed": self.extraction_failed,
        }


def fallback_analysis(
    question: str, *, model: str | None = None, reason: str = "fallback"
) -> IssueAnalysis:
    """Safe deterministic fallback when issue extraction fails or returns malformed JSON."""
    clean_q = _clean_str(question, max_len=500) or question.strip()
    foreign, markers = detect_foreign_jurisdiction(clean_q, [])
    return IssueAnalysis(
        query_type="direct_statute",
        total_issues_detected=1,
        issues=(LegalIssue(id="issue_1", summary=clean_q),),
        issues_truncated=False,
        omitted_issue_summaries=(),
        needs_scope_clarification=False,
        extracted_entities=ExtractedEntities(),
        statute_queries=(),
        judgment_queries=(),
        foreign_jurisdiction_detected=foreign,
        foreign_jurisdiction_markers=tuple(markers),
        validation_warnings=(f"extraction_fallback:{reason}",),
        extraction_failed=True,
        model=model,
    )


def parse_issue_analysis(raw: str, question: str, *, model: str | None = None) -> IssueAnalysis:
    """Parse and strictly validate LLM JSON output into ``IssueAnalysis``."""
    data = _extract_json_object(raw)
    if data is None:
        return fallback_analysis(question, model=model, reason="invalid_json")

    warnings: list[str] = []
    qtype_raw = data.get("query_type")
    query_type: QueryType = qtype_raw if qtype_raw in _VALID_QUERY_TYPES else "direct_statute"
    if qtype_raw not in _VALID_QUERY_TYPES:
        warnings.append("defaulted_query_type")

    # Extract and deduplicate raw issues without silently losing overflow.
    raw_issues = data.get("issues")
    if not isinstance(raw_issues, list):
        return fallback_analysis(question, model=model, reason="missing_issues_list")

    cleaned_issues: list[str] = []
    seen_issue_lower: set[str] = set()
    for item in raw_issues:
        summary = _clean_str(item.get("summary") if isinstance(item, dict) else item, max_len=240)
        if summary and summary.lower() not in seen_issue_lower:
            seen_issue_lower.add(summary.lower())
            cleaned_issues.append(summary)

    if not cleaned_issues:
        return fallback_analysis(question, model=model, reason="empty_issues")

    omitted_raw = data.get("omitted_issue_summaries")
    omitted_list: list[str] = []
    if isinstance(omitted_raw, list):
        for item in omitted_raw:
            s = _clean_str(item, max_len=240)
            if s and s.lower() not in seen_issue_lower:
                seen_issue_lower.add(s.lower())
                omitted_list.append(s)

    # If the model returned > MAX_ACTIVE_ISSUES in "issues", move overflow explicitly to omitted.
    if len(cleaned_issues) > MAX_ACTIVE_ISSUES:
        overflow = cleaned_issues[MAX_ACTIVE_ISSUES:]
        cleaned_issues = cleaned_issues[:MAX_ACTIVE_ISSUES]
        omitted_list = overflow + omitted_list

    active_issues = tuple(
        LegalIssue(id=f"issue_{idx}", summary=summary)
        for idx, summary in enumerate(cleaned_issues, start=1)
    )
    valid_issue_ids = {i.id for i in active_issues}

    reported_total = data.get("total_issues_detected")
    computed_total = len(active_issues) + len(omitted_list)
    if isinstance(reported_total, int) and reported_total >= computed_total:
        total_detected = reported_total
    else:
        total_detected = computed_total

    issues_truncated = (
        bool(data.get("issues_truncated"))
        or bool(omitted_list)
        or total_detected > len(active_issues)
    )
    needs_scope_clarification = bool(data.get("needs_scope_clarification")) or issues_truncated

    # Separate entity validation.
    user_sec_tokens = _user_section_tokens(question)
    ent_raw = data.get("extracted_entities")
    ent_dict = ent_raw if isinstance(ent_raw, dict) else {}

    known_statutes: list[str] = []
    unverified_statutes: list[str] = []
    if isinstance(ent_dict.get("statutes"), list):
        for s in ent_dict["statutes"]:
            cs = _clean_str(s, max_len=120)
            if not cs:
                continue
            matched = next((code for code, pat in _KNOWN_STATUTE_PATTERNS if pat.search(cs)), None)
            if matched:
                if matched not in known_statutes:
                    known_statutes.append(matched)
            else:
                if cs not in unverified_statutes:
                    unverified_statutes.append(cs)
                    warnings.append(f"unverified_statute:{cs[:40]}")

    validated_sections: list[str] = []
    if isinstance(ent_dict.get("sections"), list):
        for sec in ent_dict["sections"]:
            cs = _clean_str(sec, max_len=40)
            if not cs:
                continue
            tok = normalize_section_token(cs)
            if tok and tok in user_sec_tokens:
                if tok not in validated_sections:
                    validated_sections.append(tok)
            else:
                warnings.append(f"dropped_hallucinated_entity_section:{cs[:20]}")

    jurisdictions: list[str] = []
    if isinstance(ent_dict.get("jurisdictions"), list):
        for j in ent_dict["jurisdictions"]:
            cj = _clean_str(j, max_len=60)
            if cj and cj.lower() not in {x.lower() for x in jurisdictions}:
                jurisdictions.append(cj)

    concepts: list[str] = []
    if isinstance(ent_dict.get("legal_concepts"), list):
        for c in ent_dict["legal_concepts"]:
            cc = _clean_str(c, max_len=80)
            if cc and cc.lower() not in {x.lower() for x in concepts}:
                concepts.append(cc)
            if len(concepts) >= MAX_LEGAL_CONCEPTS:
                break

    foreign, foreign_markers = detect_foreign_jurisdiction(question, jurisdictions)

    def _parse_queries(
        raw_list: Any,
        prefix: str,
        cap: int,
        seen_global: set[str],
    ) -> tuple[RetrievalQuery, ...]:
        if not isinstance(raw_list, list):
            return ()
        out: list[RetrievalQuery] = []
        q_lower = " ".join(question.lower().split())
        for item in raw_list:
            if isinstance(item, str):
                raw_q = item
                issue_indices: list[Any] = [0]
            elif isinstance(item, dict):
                raw_q = item.get("query", "")
                issue_indices = item.get("issue_indices") or item.get("issue_ids") or [0]
            else:
                continue
            q_text = _clean_str(raw_q, max_len=MAX_QUERY_CHARS)
            if not q_text:
                continue
            q_text = _strip_hallucinated_sections(q_text, user_sec_tokens, warnings)
            if not q_text:
                continue
            norm = q_text.lower()
            if norm == q_lower or norm in seen_global:
                continue
            seen_global.add(norm)

            mapped_ids: list[str] = []
            if isinstance(issue_indices, list):
                for idx in issue_indices:
                    if isinstance(idx, int) and 0 <= idx < len(active_issues):
                        iid = active_issues[idx].id
                    elif isinstance(idx, str) and idx in valid_issue_ids:
                        iid = idx
                    else:
                        continue
                    if iid not in mapped_ids:
                        mapped_ids.append(iid)
            if not mapped_ids:
                mapped_ids = [active_issues[0].id]

            out.append(
                RetrievalQuery(
                    id=f"{prefix}_{len(out) + 1}",
                    issue_ids=tuple(mapped_ids),
                    query=q_text,
                )
            )
            if len(out) >= cap:
                break
        return tuple(out)

    seen_queries: set[str] = set()
    statute_queries = _parse_queries(
        data.get("statute_queries"), "sq", MAX_STATUTE_QUERIES, seen_queries
    )
    judgment_queries = _parse_queries(
        data.get("judgment_queries"), "jq", MAX_JUDGMENT_QUERIES, seen_queries
    )

    return IssueAnalysis(
        query_type=query_type,
        total_issues_detected=total_detected,
        issues=active_issues,
        issues_truncated=issues_truncated,
        omitted_issue_summaries=tuple(omitted_list),
        needs_scope_clarification=needs_scope_clarification,
        extracted_entities=ExtractedEntities(
            statutes=tuple(known_statutes),
            unverified_statutes=tuple(unverified_statutes),
            sections=tuple(validated_sections),
            jurisdictions=tuple(jurisdictions),
            legal_concepts=tuple(concepts),
        ),
        statute_queries=statute_queries,
        judgment_queries=judgment_queries,
        foreign_jurisdiction_detected=foreign,
        foreign_jurisdiction_markers=tuple(foreign_markers),
        validation_warnings=tuple(warnings),
        extraction_failed=False,
        model=model,
    )


def extract_issues(
    gateway: ModelGateway,
    question: str,
    allowed_providers: list[str] | None,
    *,
    override: ProviderConfig | None = None,
    max_tokens: int | None = None,
) -> tuple[IssueAnalysis, dict[str, Any]]:
    """Run ``issue-extract-v1`` via the gateway and return ``(IssueAnalysis, call_record)``.

    Leaves ``max_tokens=None`` by default so ``ModelGateway.chat`` grants the full generation
    budget (4096) with automatic retry (8192) for reasoning models like Nemotron-3.5.
    """
    call_meta: dict[str, Any] = {
        "stage": "issue_extraction",
        "role": "generation",
        "prompt_version": issue_extract_v1.VERSION,
        "prompt_sha256": prompt_sha256(),
        "temperature": 0.0,
        "max_tokens": max_tokens,
        "retry_count": 0,
        "cache_hit": False,
    }
    try:
        result = gateway.chat(
            "generation",
            [
                {"role": "system", "content": issue_extract_v1.SYSTEM},
                {"role": "user", "content": issue_extract_v1.user_message(question)},
            ],
            allowed_providers,
            override=override,
            max_tokens=max_tokens,
            temperature=0.0,
        )
    except GatewayError as exc:
        call_meta |= {
            "provider": exc.provider_id,
            "model_id": None,
            "status": "error",
            "error_type": "GatewayError",
            "error_message_redacted": exc.reason,
        }
        return fallback_analysis(question, reason="gateway_error"), call_meta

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
    analysis = parse_issue_analysis(result.text, question, model=result.model)
    return analysis, call_meta
