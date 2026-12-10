"""Answer a research question with checked, stored citations (#20, ai.v1 ``answerQuestion``).

    detect language → translate (Urdu / Roman Urdu only, #281) → retrieve (#19) → prompt with
      numbered passages → generation (gateway, allow-list only) → parse [[p:N]] markers, quotes
      and English claims → existence check → support check (only if existence passed) →
      status → one transaction:
        ai.answer_traces + ai.citations + ai.verifications → read the statuses back → response

- **Fails closed.** A request whose allow-list has no configured generation provider is refused
  before any work (``NoProviderError`` → 503, SEC-11).
- **Unanswerable** (FR-RES-9): nothing retrieved, the model replies NOT_ANSWERABLE, or its answer
  cites nothing. The response is ``answerable=false`` with no citations, and the trace is kept.
- **Statuses come from the store** (FR-TRUST-10): what the response shows is what was read back.
- A marker that points at a passage number the model was not shown cannot be attributed to any
  source, so it is removed from the text and counted in the trace (``models.invalid_markers``).
- **Urdu and Roman Urdu** (PRD §8.3, FR-LANG-1, #281). The answer language is the caller's, or
  else the one ``research.language.detect`` reads from the question. Whether the question is
  translated depends on the question's own text: an Urdu or Roman-Urdu question is translated
  to English (prompt ``translate-v2``, generation role), and every search (dense, sparse
  and the reranker) reads the English. bge-m3 misses on Roman Urdu (#292), and on Urdu
  script it was never better than the translation and sometimes missed outright (#303). A caller who sets Urdu but types English needs no translation. A non-English
  answer uses prompt ``answer-v2``, whose English claims the trust layer checks; English
  answers stay on ``answer-v1``. The trace's ``models`` keeps the original question, its
  detected language, the translation and the prompt version: the audit record of both
  versions that §8.3 step 2 asks for. English questions store no question text, as before.
- **Law as of a date** (FR-RES-11, FR-TEMP-5/6, PRD §10.4, #283). Each statute passage's
  section is looked up in the curated history (``temporal.lookup``, a fixed few queries per
  answer) on ``law_as_of``, or today without one. When a curated version other than the
  current one was in force on that date, its text replaces the passage's before generation, so
  the model quotes, and the existence check verifies, the law as it stood. Several chunks of
  one such section become one passage. Otherwise (current version, before the recorded
  history, not in force, not curated) the current text stays and is never called historical.
  Each statute citation stores the deterministic ``temporal`` block, and the trace's
  ``models.temporal`` lists the lookups (ids, dates and outcomes, no text).
"""

from __future__ import annotations

import dataclasses
import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any, Literal

from sqlalchemy import Engine

from caseguard_ai.gateway.client import GatewayError, ModelGateway
from caseguard_ai.gateway.providers import ProviderConfig
from caseguard_ai.graph.expand import (
    DEFAULT_CONSTRAINT_DEMOTION,
    DEFAULT_DEPTH,
    expand_and_constrain,
    graph_legal_status,
)
from caseguard_ai.ingest.embedder import Embedder
from caseguard_ai.research import language as lang
from caseguard_ai.research import store
from caseguard_ai.research.evidence_gate import GateDecision, assess_evidence
from caseguard_ai.research.issue_extract import IssueAnalysis, extract_issues
from caseguard_ai.research.parse import Reply, parse_reply
from caseguard_ai.research.prompts import answer_b0_v1 as b0_prompt
from caseguard_ai.research.prompts import answer_v1 as prompt
from caseguard_ai.research.prompts import answer_v2 as prompt_v2
from caseguard_ai.research.prompts import answer_v3 as prompt_v3
from caseguard_ai.research.prompts import rewrite_v1, translate_v2
from caseguard_ai.retrieval.hybrid import Passage, Retrieval, Scope, retrieve
from caseguard_ai.retrieval.multi_query import (
    DEFAULT_SPLIT_CONFIG,
    SplitRetrievalConfig,
    retrieve_multi_single_pool,
    retrieve_split,
)
from caseguard_ai.retrieval.reranker import Reranker
from caseguard_ai.temporal.lookup import Coverage, coverage_for, section_key
from caseguard_ai.trust.status import VERIFIER_VERSION
from caseguard_ai.trust.support import SupportChecker
from caseguard_ai.trust.verify import passage_heading, quote_languages, tidy, verify_markers

HISTORY_TURNS = 6  # recent turns sent to the model; small models lose the passages otherwise
UNANSWERABLE_TEXT = (
    "The sources in the corpus do not answer this question, so no answer is given. "
    "Try rephrasing it, or name the statute or section you mean."
)
# What a "law as of" date changed (FR-RES-11), in the answer's language. Sections with a
# curated history are quoted as they stood on the date (#283); each citation says which.
AS_OF_NOTES = {
    "en": (
        "Law as of {d}: judgments decided after this date were left out. Statute sections "
        "with a recorded history are quoted as they stood on that date; other statute text is "
        "the current version. Each citation says which."
    ),
    "ur": (
        "{d} کے مطابق قانون: اس تاریخ کے بعد کے فیصلے شامل نہیں کیے گئے۔ جن دفعات کی ترامیم "
        "کی تاریخ ریکارڈ میں موجود ہے ان کا متن اس تاریخ کے مطابق ہے؛ باقی قوانین کا متن موجودہ "
        "ہے۔ ہر حوالہ "
        "بتاتا ہے کہ کون سا متن ہے۔"
    ),
    "roman_ur": (
        "{d} ke mutabiq qanoon: is tareekh ke baad ke faislay shamil nahin kiye gaye. Jin dafaat "
        "ki tarmeemon ki tareekh record mein hai un ka matan is tareekh ke mutabiq hai; baqi "
        "qawaneen ka matan maujooda version hai. Har hawala batata hai ke kaun sa matan hai."
    ),
}


def as_of_note(law_as_of: date, language: str) -> str:
    return AS_OF_NOTES.get(language, AS_OF_NOTES["en"]).format(d=law_as_of.isoformat())


@dataclass(frozen=True)
class Question:
    request_id: uuid.UUID
    question: str
    scope: Scope
    language: str | None = None  # None: detected from the question (§8.3 step 1)
    law_as_of: date | None = None
    history: list[tuple[str, str]] = field(default_factory=list)  # (role, content)
    allowed_providers: list[str] | None = None
    # A user's own key and model for the generation role (FR-SET-2). Lives for this request only.
    generation_override: ProviderConfig | None = None


def _heading(p: Passage, coverage: dict[uuid.UUID, Coverage]) -> str:
    """The passage's heading, plus the version when its text is a historical one."""
    heading = passage_heading(p)
    c = coverage.get(p.chunk_id)
    if c is not None and c.historical and c.as_of.version is not None:
        v = c.as_of.version
        heading += f" (text in force on {c.as_of.on}: version of {v.valid_from} to {v.valid_to})"
    return heading


def as_of_text(found: Retrieval, coverage: dict[uuid.UUID, Coverage]) -> Retrieval:
    """``found`` with each historical section's passage text replaced by the version in force
    on the date (FR-TEMP-5). Later chunks of a replaced section are dropped: the version is the
    whole section, so it is shown once. Everything else is kept as retrieved."""
    if not any(c.historical for c in coverage.values()):
        return found
    passages: list[Passage] = []
    seen: set[tuple[str, str]] = set()
    for p in found.passages:
        c = coverage.get(p.chunk_id)
        if c is None or not c.historical or c.as_of.version is None:
            passages.append(p)
            continue
        key = (c.as_of.act_code, section_key(c.as_of.section_id))
        if key in seen:
            continue
        seen.add(key)
        passages.append(dataclasses.replace(p, text=c.as_of.version.text))
    return dataclasses.replace(found, passages=passages)


def _messages(
    q: Question,
    passages: list[Passage],
    language: str,
    english: str | None,
    coverage: dict[uuid.UUID, Coverage] | None = None,
) -> list[dict[str, str]]:
    localised = language != lang.EN
    system = prompt_v2.SYSTEM if localised else prompt.SYSTEM
    messages = [{"role": "system", "content": system}]
    for role, content in q.history[-HISTORY_TURNS:]:
        messages.append({"role": role, "content": content})
    numbered = [(_heading(p, coverage or {}), p.text) for p in passages]
    if localised:
        body = prompt_v2.user_message(q.question, numbered, language, english)
    else:
        body = prompt.user_message(q.question, numbered, language)
    messages.append({"role": "user", "content": body})
    return messages


def _v3_messages(
    q: Question,
    passages: list[Passage],
    language: str,
    english: str | None,
    decision: GateDecision,
    coverage: dict[uuid.UUID, Coverage] | None = None,
) -> list[dict[str, str]]:
    messages = [{"role": "system", "content": prompt_v3.system_prompt(language)}]
    for role, content in q.history[-HISTORY_TURNS:]:
        messages.append({"role": role, "content": content})
    numbered = [(_heading(p, coverage or {}), p.text) for p in passages]

    def _fmt(items: Any) -> list[str]:
        out: list[str] = []
        for a in items:
            ps = ", ".join(f"[p:{n}]" for n in a.supporting_passages)
            note = f" ({a.basis_or_gap})" if a.basis_or_gap else ""
            out.append(f"{a.issue_id}: {a.issue_summary}" + (f" [{ps}]" if ps else "") + note)
        return out

    mode = "standard" if decision.execution_outcome == "generate_standard" else "qualified"
    caution = (
        "Automated evidence sufficiency assessment failed; answer strictly what is directly "
        "supported by the passages and flag all unassessed issues."
        if decision.execution_outcome == "failed_fallback"
        else None
    )
    body = prompt_v3.user_message(
        q.question,
        numbered,
        language,
        mode=mode,
        supported_lines=_fmt(decision.supported),
        partial_lines=_fmt(decision.partial),
        unsupported_lines=_fmt(decision.unsupported),
        missing_evidence=decision.missing_factual_evidence,
        clarifications=decision.required_clarification,
        english=english,
        caution_banner=caution,
    )
    messages.append({"role": "user", "content": body})
    return messages


RetrievalSetting = Literal["none", "dense", "hybrid"]


@dataclass(frozen=True)
class PipelineConfig:
    """Which parts of the pipeline run (PRD §11 baselines, #276, plan 0093). The default is B2.

    - ``retrieval``: ``hybrid`` (dense + sparse + RRF), ``dense`` (dense only, no fusion), or
      ``none`` (B0: no passages).
    - ``rerank``: cross-encoder over the candidates. Ignored when ``retrieval`` is ``none``.
    - ``rewrite``: rewrite-v1 in statute vocabulary (#303). Replaced by ``issue_extraction`` in B3.
    - ``issue_extraction``: structured multi-issue extraction + query generation (plan 0093).
    - ``split_retrieval``: separate statute/rule vs judgment retrieval + rank-aggregated rerank.
    - ``evidence_gate``: 5-state issue-level model-assisted evidence gate (fail-closed default).
    - ``graph``: FR-RES-3 Knowledge Graph expansion & constraint step (public corpus only).
    """

    retrieval: RetrievalSetting = "hybrid"
    rerank: bool = True
    rewrite: bool = True
    issue_extraction: bool = False
    split_retrieval: bool = False
    evidence_gate: bool = False
    graph: bool = False
    graph_depth: int = DEFAULT_DEPTH
    constraint_demotion: float = DEFAULT_CONSTRAINT_DEMOTION
    allow_uncalibrated_gate_fallback: bool = False
    split_config: SplitRetrievalConfig = DEFAULT_SPLIT_CONFIG

    @property
    def label(self) -> str:
        reranked = self.rerank and self.retrieval != "none"
        rewritten = self.rewrite and self.retrieval == "hybrid" and not self.issue_extraction
        parts = [self.retrieval]
        if reranked:
            parts.append("rerank")
        if rewritten:
            parts.append("rewrite")
        if self.issue_extraction and self.retrieval == "hybrid":
            parts.append("issue")
        if self.split_retrieval and self.retrieval == "hybrid":
            parts.append("split")
        if self.graph and self.retrieval != "none":
            parts.append(f"graph(d{self.graph_depth})")
        if self.evidence_gate and self.retrieval != "none":
            parts.append("gate")
        return "+".join(parts)


DEFAULT_PIPELINE = PipelineConfig()


@dataclass
class Generated:
    """What retrieval and generation produced, before any check or write."""

    found: Retrieval
    reply: Reply
    raw: str | None  # the model's reply as sent; None when the model was not called
    provider: str | None
    models: dict[str, Any]
    language: str  # the answer's language
    translation: str | None = None  # the question in English, when it was translated
    # Each statute passage's curated history on the date, by chunk id (#283).
    coverage: dict[uuid.UUID, Coverage] = field(default_factory=dict)
    gate_decision: GateDecision | None = None
    issue_analysis: IssueAnalysis | None = None
    model_calls: list[dict[str, Any]] = field(default_factory=list)

    @property
    def temporal(self) -> dict[uuid.UUID, dict[str, Any]]:
        """The citations' ``temporal`` blocks, by chunk id."""
        return {chunk: c.block() for chunk, c in self.coverage.items()}

    @property
    def numbered(self) -> dict[int, Passage]:
        return {i: p for i, p in enumerate(self.found.passages, start=1)}


def _b0_messages(q: Question, language: str) -> list[dict[str, str]]:
    messages = [{"role": "system", "content": b0_prompt.SYSTEM}]
    for role, content in q.history[-HISTORY_TURNS:]:
        messages.append({"role": role, "content": content})
    messages.append({"role": "user", "content": b0_prompt.user_message(q.question, language)})
    return messages


def translate(gateway: ModelGateway, q: Question, question_language: str) -> tuple[str, str]:
    """The question in English (§8.3 step 2) and the model that wrote it. An empty reply
    falls back to the original question, so retrieval still has something to search."""
    result = gateway.chat(
        "generation",
        [
            {"role": "system", "content": translate_v2.SYSTEM},
            {"role": "user", "content": translate_v2.user_message(q.question, question_language)},
        ],
        q.allowed_providers,
        override=q.generation_override,
    )
    return translate_v2.parse(result.text) or q.question, result.model


def rewrite(gateway: ModelGateway, q: Question, english: str) -> tuple[str, str | None]:
    """Search terms for ``english`` in statute vocabulary (#303) and the model that wrote
    them. A failed or empty rewrite gives "" and retrieval searches the question alone: the
    rewrite can only add candidates, so losing it never fails the answer."""
    try:
        result = gateway.chat(
            "generation",
            [
                {"role": "system", "content": rewrite_v1.SYSTEM},
                {"role": "user", "content": rewrite_v1.user_message(english)},
            ],
            q.allowed_providers,
            override=q.generation_override,
        )
    except GatewayError:
        return "", None
    return rewrite_v1.parse(result.text), result.model


def generate(
    engine: Engine,
    q: Question,
    *,
    gateway: ModelGateway,
    embedder: Embedder,
    reranker: Reranker,
    support_checker: SupportChecker,
    config: PipelineConfig = DEFAULT_PIPELINE,
) -> Generated:
    """Retrieve (as ``config`` says), prompt and parse. Fails closed before any work. Reads
    the database only; ``answer_question`` checks and stores what this returns."""
    question_language = lang.detect(q.question)
    language = q.language or question_language
    gateway.provider_for("generation", q.allowed_providers, q.generation_override)

    if config.retrieval == "none":
        models: dict[str, Any] = {
            "prompt": b0_prompt.VERSION,
            "verifier": VERIFIER_VERSION,
            "pipeline": config.label,
        }
        result = gateway.chat(
            "generation",
            _b0_messages(q, language),
            q.allowed_providers,
            override=q.generation_override,
        )
        models["generation"] = result.model
        return Generated(
            Retrieval(passages=[]),
            parse_reply(result.text),
            result.text,
            result.provider_id,
            models,
            language,
        )

    model_calls: list[dict[str, Any]] = []
    english: str | None = None
    translated: dict[str, Any] = {}
    if question_language != lang.EN:
        t_start = time.perf_counter()
        english, translator = translate(gateway, q, question_language)
        model_calls.append(
            {
                "stage": "translation",
                "role": "generation",
                "model_id": translator,
                "prompt_version": translate_v2.VERSION,
                "latency_ms": round((time.perf_counter() - t_start) * 1000),
                "status": "ok",
                "retry_count": 0,
                "cache_hit": False,
            }
        )
        translated = {
            "question_language": question_language,
            "translate_prompt": translate_v2.VERSION,
            "translation_model": translator,
            "question_original": q.question,
            "question_en": english,
        }

    search_question = english or q.question
    searched: dict[str, Any] = {}
    extra_queries: list[str] = []
    analysis: IssueAnalysis | None = None

    if config.issue_extraction and config.retrieval == "hybrid":
        analysis, ie_call = extract_issues(
            gateway,
            search_question,
            q.allowed_providers,
            override=q.generation_override,
        )
        model_calls.append(ie_call)
    elif config.rewrite and config.retrieval == "hybrid":
        r_start = time.perf_counter()
        search, rewriter = rewrite(gateway, q, search_question)
        model_calls.append(
            {
                "stage": "rewrite",
                "role": "generation",
                "model_id": rewriter,
                "prompt_version": rewrite_v1.VERSION,
                "latency_ms": round((time.perf_counter() - r_start) * 1000),
                "status": "ok" if rewriter else "error",
                "retry_count": 0,
                "cache_hit": False,
            }
        )
        searched = {"rewrite_prompt": rewrite_v1.VERSION, "rewrite_model": rewriter}
        if search:
            searched["search_query"] = search
            extra_queries.append(search)

    graph_expander = (
        (
            lambda conn, seeds, as_of: expand_and_constrain(
                conn,
                seeds,
                as_of,
                depth=config.graph_depth,
                constraint_demotion=config.constraint_demotion,
            )
        )
        if config.graph
        else None
    )

    ret_start = time.perf_counter()
    with engine.connect() as conn:
        if config.split_retrieval and config.retrieval == "hybrid":
            s_queries = (
                [rq.query for rq in analysis.statute_queries]
                if analysis is not None
                else list(extra_queries)
            )
            j_queries = (
                [rq.query for rq in analysis.judgment_queries]
                if analysis is not None
                else list(extra_queries)
            )
            found = retrieve_split(
                conn,
                search_question,
                q.scope,
                embedder,
                reranker,
                statute_queries=s_queries,
                judgment_queries=j_queries,
                query_type=analysis.query_type if analysis is not None else "direct_statute",
                law_as_of=q.law_as_of,
                rerank=config.rerank,
                cfg=config.split_config,
                graph_expander=graph_expander,
            )
        elif config.issue_extraction and config.retrieval == "hybrid":
            combined_extras = list(
                dict.fromkeys(
                    [rq.query for rq in (analysis.statute_queries if analysis else ())]
                    + [rq.query for rq in (analysis.judgment_queries if analysis else ())]
                )
            )[:4]
            found = retrieve_multi_single_pool(
                conn,
                search_question,
                q.scope,
                embedder,
                reranker,
                extra_queries=combined_extras,
                law_as_of=q.law_as_of,
                rerank=config.rerank,
                graph_expander=graph_expander,
            )
        else:
            found = retrieve(
                conn,
                search_question,
                q.scope,
                embedder,
                reranker,
                law_as_of=q.law_as_of,
                mode=config.retrieval,
                rerank=config.rerank,
                extra_queries=extra_queries,
                graph_expander=graph_expander,
            )
        coverage = coverage_for(conn, found.passages, q.law_as_of)
    ret_ms = round((time.perf_counter() - ret_start) * 1000)
    model_calls.append(
        {
            "stage": "embedding",
            "role": "embedding",
            "model_id": embedder.model_id,
            "revision": getattr(embedder, "revision", "unknown"),
            "latency_ms": ret_ms,
            "status": "ok",
            "retry_count": 0,
            "cache_hit": False,
        }
    )
    if config.rerank and found.passages:
        model_calls.append(
            {
                "stage": "reranker",
                "role": "reranker",
                "model_id": reranker.model_id,
                "revision": getattr(reranker, "revision", "unknown"),
                "latency_ms": None,
                "status": "ok",
                "retry_count": 0,
                "cache_hit": False,
            }
        )
    found = as_of_text(found, coverage)
    passages = found.passages
    localised = language != lang.EN
    active_prompt = (
        prompt_v3.VERSION
        if config.evidence_gate
        else (prompt_v2.VERSION if localised else prompt.VERSION)
    )
    models = {
        "embedding": f"{embedder.model_id}@{embedder.revision}",
        "reranker": reranker.model_id,
        "prompt": active_prompt,
        "verifier": VERIFIER_VERSION,
        "support": support_checker.model_id,
    }
    if config != DEFAULT_PIPELINE:  # production traces keep their exact shape
        models["pipeline"] = config.label
        if not config.rerank:
            models.pop("reranker")
    if localised:
        models["language"] = language
    models |= translated
    models |= searched
    if analysis is not None:
        models["issue_extraction"] = analysis.trace()
    if found.graph is not None:
        models["graph"] = found.graph
    if found.tracks is not None:
        models["tracks"] = found.tracks
    if coverage:
        models["temporal"] = [
            coverage[p.chunk_id].trace(p.chunk_id) for p in passages if p.chunk_id in coverage
        ]

    gate_decision: GateDecision | None = None
    if config.evidence_gate:
        from caseguard_ai.research.issue_extract import fallback_analysis

        gate_analysis = analysis or fallback_analysis(search_question, reason="not_run")
        gate_decision, gate_call = assess_evidence(
            gateway,
            search_question,
            gate_analysis,
            passages,
            q.allowed_providers,
            override=q.generation_override,
            allow_uncalibrated_gate_fallback=config.allow_uncalibrated_gate_fallback,
        )
        if gate_call is not None:
            model_calls.append(gate_call)
        models["evidence_gate"] = gate_decision.trace()

    reply = Reply(answerable=False)
    provider: str | None = None
    raw: str | None = None
    should_call_gen = bool(passages) and (gate_decision is None or gate_decision.should_generate)
    if should_call_gen:
        messages = (
            _v3_messages(q, passages, language, english, gate_decision, coverage)
            if gate_decision is not None
            else _messages(q, passages, language, english, coverage)
        )
        result = gateway.chat(
            "generation",
            messages,
            q.allowed_providers,
            override=q.generation_override,
        )
        provider = result.provider_id
        models["generation"] = result.model
        usage = result.usage or {}
        model_calls.append(
            {
                "stage": "generation",
                "role": "generation",
                "provider": result.provider_id,
                "model_id": result.model,
                "prompt_version": active_prompt,
                "latency_ms": result.latency_ms,
                "finish_reason": result.finish_reason,
                "status": "ok",
                "retry_count": 0,
                "cache_hit": False,
                "prompt_tokens": usage.get("prompt_tokens"),
                "completion_tokens": usage.get("completion_tokens"),
                "total_tokens": usage.get("total_tokens"),
            }
        )
        raw = result.text
        reply = parse_reply(result.text)
    return Generated(
        found,
        reply,
        raw,
        provider,
        models,
        language,
        english,
        coverage,
        gate_decision=gate_decision,
        issue_analysis=analysis,
        model_calls=model_calls,
    )


def answer_question(
    engine: Engine,
    q: Question,
    *,
    gateway: ModelGateway,
    embedder: Embedder,
    reranker: Reranker,
    support_checker: SupportChecker,
    stale_days: int | None = None,  # FR-TRUST-6 review window; None = never flag "stale"
    config: PipelineConfig = DEFAULT_PIPELINE,
) -> dict[str, Any]:
    started = time.perf_counter()
    g = generate(
        engine,
        q,
        gateway=gateway,
        embedder=embedder,
        reranker=reranker,
        support_checker=support_checker,
        config=config,
    )
    found, reply, models, provider, language = g.found, g.reply, g.models, g.provider, g.language
    passages = found.passages

    now = datetime.now(UTC)  # one clock for every citation in this answer
    numbered = g.numbered
    languages = quote_languages(engine, passages) if reply.answerable else {}
    with engine.begin() as conn:
        graph_statuses = graph_legal_status(conn, passages, q.law_as_of) if reply.answerable else {}
        verified = verify_markers(
            conn,
            reply,
            numbered,
            support_checker=support_checker,
            allowed_providers=q.allowed_providers,
            languages=languages,
            now=now,
            stale_days=stale_days,
            answer_language=language,
            temporal=g.temporal,
            graph_statuses=graph_statuses,
        )
        new = verified.citations
        answerable = reply.answerable and bool(new)
        models["invalid_markers"] = verified.invalid_markers
        store.write_answer(
            conn,
            request_id=q.request_id,
            answerable=answerable,
            trace=found.trace(),
            models=models,
            provider=provider,
            latency_ms=round((time.perf_counter() - started) * 1000),
            new_citations=new if answerable else [],
        )

    note = {"asOfNote": as_of_note(q.law_as_of, language)} if q.law_as_of else {}
    if not answerable:
        return {
            "requestId": str(q.request_id),
            "answerable": False,
            "language": language,
            "text": UNANSWERABLE_TEXT,
            "citations": [],
            **note,
        }
    with engine.connect() as conn:
        stored = store.read_citations(conn, [c.id for c in new])
    return {
        "requestId": str(q.request_id),
        "answerable": True,
        "language": language,
        "text": tidy(verified.text),
        "citations": stored,
        **note,
    }
