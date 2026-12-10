"""Run the PRD §11 baselines over the test set and score them (#276, FR-EVAL-4, FR-EVAL-6).

    pnpm eval:run -- --baseline B2 --limit 3
    pnpm eval:run -- --baseline all --providers nvidia-nim
    pnpm eval:run -- --baseline B1 --heldout          # the frozen held-out set: measured runs only
    pnpm eval:run -- compare eval/runs/a.json eval/runs/b.json
    pnpm eval:run -- --baseline B2 --language roman_ur   # the rows' Roman-Urdu phrasings
    pnpm eval:run -- compare-lang eval/runs/<english>.json eval/runs/<urdu>.json   # FR-LANG-1

Baselines (PRD §11): **B0** the LLM alone, no passages (prompt ``answer-b0-v1``); **B1** dense
retrieval only, no sparse search, no fusion, no rerank; **B2** hybrid + RRF + rerank, the
production pipeline. "Full" (B2 + graph) waits until graph expansion is wired into research.

Every run is scored deterministically against the gold ``{act, section}`` of each row (no RAGAS
yet) and written to ``eval/runs/<UTC timestamp>-<baseline>.json`` with its full configuration
(FR-EVAL-4), so two runs can be compared.

**Nothing is written to the database.** Each question goes through ``research.answer.generate``
and ``trust.verify.verify_markers`` on a read-only connection, the same steps
``answer_question`` takes, but without ``store.write_answer``: an evaluation sweep would
otherwise fill ``ai.answer_traces`` with hundreds of scratch answers. The run file keeps what a
trace would (ranked-list sizes, models, statuses), so nothing is lost.

**Urdu and Roman Urdu** (FR-LANG-1, PRD §8.3, #281): ``--language ur`` or ``--language
roman_ur`` runs only the rows that have that phrasing (``urdu`` / ``roman_urdu``), asking it
in that language. ``compare-lang`` then takes an English run and an Urdu run of the same
baseline and reports, row by row, whether the cited ``{act, section}`` sets match.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import re
import statistics
import sys
import time
import uuid
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from caseguard_ai.eval.manifest import (
    assert_no_secrets,
    build_manifest_v2_section,
)
from caseguard_ai.eval.testset import ACTS, FROZEN, sha256
from caseguard_ai.eval.testset import ROOT as TESTSET_ROOT
from caseguard_ai.graph.expand import graph_legal_status
from caseguard_ai.research.answer import (
    DEFAULT_PIPELINE,
    Generated,
    PipelineConfig,
    Question,
    generate,
)
from caseguard_ai.research.parse import answer_text
from caseguard_ai.research.prompts import (
    answer_b0_v1,
    answer_v1,
    answer_v2,
    answer_v3,
    evidence_gate_v1,
    issue_extract_v1,
    rewrite_v1,
    translate_v2,
)
from caseguard_ai.retrieval import hybrid
from caseguard_ai.retrieval.hybrid import Passage, Scope
from caseguard_ai.retrieval.multi_query import JUDGMENT_KINDS, STATUTE_KINDS
from caseguard_ai.retrieval.rrf import RRF_K
from caseguard_ai.trust.prompts import support_v1
from caseguard_ai.trust.status import VERIFIER_VERSION
from caseguard_ai.trust.verify import verify_markers

RUNS = TESTSET_ROOT.parent / "runs"
REPO = TESTSET_ROOT.parents[1]
# The corpus the test set was frozen against (eval/testset/README.md, "Freezing").
CORPUS_LABEL = "eval-frozen-2"
# What each pinned corpus holds, so a run can't claim a label the database doesn't hold. Only
# properties of the corpus itself: the AI schema head moves on after a dump (0004 came after
# eval-frozen-2 was made at 0003), so it is recorded but never compared.
CORPUS_PINS: dict[str, dict[str, str]] = {
    # dumps/2026-11-28-4 (docs/engineering/session-handoff.md)
    "eval-frozen-2": {"chunker_version": "2", "documents": "56658", "chunks": "60769"},
}
RUN_FORMAT = 1

BASELINES: dict[str, PipelineConfig] = {
    "B0": PipelineConfig(retrieval="none", rerank=False),
    "B1": PipelineConfig(retrieval="dense", rerank=False),
    "B2": DEFAULT_PIPELINE,
    "B2+graph": PipelineConfig(retrieval="hybrid", rerank=True, rewrite=True, graph=True),
    "B2+issue": PipelineConfig(
        retrieval="hybrid", rerank=True, rewrite=False, issue_extraction=True
    ),
    "B2+split": PipelineConfig(retrieval="hybrid", rerank=True, rewrite=True, split_retrieval=True),
    "B2+issue+split": PipelineConfig(
        retrieval="hybrid",
        rerank=True,
        rewrite=False,
        issue_extraction=True,
        split_retrieval=True,
    ),
    "B3": PipelineConfig(
        retrieval="hybrid",
        rerank=True,
        rewrite=False,
        issue_extraction=True,
        split_retrieval=True,
        evidence_gate=True,
    ),
    "B3+graph": PipelineConfig(
        retrieval="hybrid",
        rerank=True,
        rewrite=False,
        issue_extraction=True,
        split_retrieval=True,
        evidence_gate=True,
        graph=True,
    ),
}
CORE_BASELINES: tuple[str, ...] = ("B0", "B1", "B2")

# One scratch scope for every evaluation question: no cases, so only the corpus is searched.
EVAL_USER = uuid.uuid5(uuid.NAMESPACE_URL, "caseguard:eval:run:user")
EVAL_ACCOUNT = uuid.uuid5(uuid.NAMESPACE_URL, "caseguard:eval:run:account")

TEMPERATURE = 0.0  # the gateway's default for every chat call

# --language → the test-set field that holds that phrasing.
PHRASINGS: dict[str, str] = {"ur": "urdu", "roman_ur": "roman_urdu"}


# ── matching a citation to the gold ─────────────────────────────────────────────────────────


def section_key(section: str | None) -> str | None:
    """One spelling per section number: "22-A", "22A" and "22 a" are all "22A"."""
    if not section:
        return None
    return re.sub(r"[\s\-]", "", section).upper()


def act_of_title(title: str | None) -> str | None:
    """The gold act code of a corpus document title, or None for anything else."""
    if not title:
        return None
    t = re.sub(r"^the\s+", "", title.strip(), flags=re.I).lower()
    # Longest prefix first, so no shorter name shadows a longer one.
    for code, prefix in sorted(ACTS.items(), key=lambda kv: -len(kv[1])):
        if t.startswith(prefix.lower()):
            return code
    return None


def gold_keys(row: dict[str, Any]) -> set[tuple[str, str]]:
    return {(g["act"], section_key(g["section"]) or "") for g in row.get("gold", [])}


# B0 cites in prose. Each act's names, as a model writes them; matched case-insensitively.
_ACT_ALIASES: dict[str, tuple[str, ...]] = {
    "FRDLA": (r"Fiscal\s+Responsibility\s+and\s+Debt\s+Limitation\s+Act",),
    "PTLA": (r"Professions?\s+Tax\s+Limitation\s+Act",),
    "PPC": (r"Pakistan\s+Penal\s+Code", r"P\.?\s?P\.?\s?C\.?"),
    "CrPC": (r"Code\s+of\s+Criminal\s+Procedure", r"Cr\.?\s?P\.?\s?C\.?"),
    "CPC": (r"Code\s+of\s+Civil\s+Procedure", r"C\.?\s?P\.?\s?C\.?"),
    "CA": (r"(?:Pakistan\s+)?Contract\s+Act",),
    "SRA": (r"Specific\s+Relief\s+Act",),
    "LA": (r"Limitation\s+Act",),
    "QSO": (r"Qanun-?\s?e-?\s?Shahadat(?:\s+Order)?", r"Q\.?\s?S\.?\s?O\.?"),
}
_ACT = "|".join(f"(?P<{code}>{'|'.join(alts)})" for code, alts in _ACT_ALIASES.items())
_KW = r"(?:sections?|ss?\.|u/s\.?|art(?:icle)?s?\.?)"
_ONE = r"\d{1,4}(?:-?[A-Z](?![a-z]))?"  # 302, 22-A, 489F
_SUB = r"(?:\s*\(\s*\w{1,4}\s*\))*"  # (1)(a): a sub-section, not a section of its own
# "302/34", "34 and 302", "302, 34", "302 read with s. 34": one act, several sections.
# A repeated keyword only after "read with": "s. 5, and section 3 of <another act>" is two.
_JOIN = (
    r"\s*(?:,\s*(?:and\s+)?|/|&|and\b|(?:read\s+with|r/w)\s*(?:(?:sections?|ss?\.|u/s\.?)\s*)?)\s*"
)
_ONE_RE = re.compile(_ONE, re.I)
_SUB_RE = re.compile(r"\(\s*\w{1,4}\s*\)")  # one "(1)" group
_NUM = rf"(?P<num>{_ONE}{_SUB}(?:{_JOIN}{_ONE}{_SUB})*)"
_YEAR = r"(?:,?\s*\d{4})?"
# "section 302 of the Pakistan Penal Code", "s. 497 Cr.P.C.", "Article 117 of the QSO" …
_NUM_FIRST = re.compile(
    rf"\b{_KW}\s*{_NUM}\s*,?\s*(?:of\s+(?:the\s+)?)?(?:{_ACT})(?![A-Za-z])", re.I
)
# … and "the Contract Act, 1872, section 10", "PPC s. 302".
_ACT_FIRST = re.compile(rf"(?<![A-Za-z])(?:{_ACT}){_YEAR}\s*,?\s*\(?{_KW}\s*{_NUM}", re.I)


def mentioned_sections(text: str | None) -> list[tuple[str, str]]:
    """The (act code, section key) pairs a prose answer names, in order, each once. A list
    ("sections 302/34 PPC", "section 34 and 302 of the PPC") gives one pair per number."""
    if not text:
        return []
    found: dict[tuple[int, int], list[tuple[str, str]]] = {}

    def pairs(m: re.Match[str]) -> list[tuple[str, str]]:
        code = next(c for c in _ACT_ALIASES if m.group(c))
        numbers = _ONE_RE.findall(_SUB_RE.sub(" ", m.group("num")))
        return [(code, section_key(n) or "") for n in numbers]

    for m in _NUM_FIRST.finditer(text):
        found[m.span()] = pairs(m)
    # "s. 22-A CrPC. Section 10 of the Contract Act": the act-first reading ("CrPC … Section
    # 10") overlaps a number-first one, which wins.
    for m in _ACT_FIRST.finditer(text):
        if not any(m.start() < end and start < m.end() for start, end in found):
            found[m.span()] = pairs(m)
    ordered = (p for span in sorted(found) for p in found[span])
    return list(dict.fromkeys(ordered))


# ── scoring ─────────────────────────────────────────────────────────────────────────────────


@dataclass
class Cited:
    act: str | None
    section: str | None
    status: str | None  # the trust status; None for B0, which has no trust layer
    correct: bool


@dataclass
class Outcome:
    """What one question produced, in the terms the metrics need."""

    answered: bool
    cited: list[tuple[str | None, str | None, str | None]]  # (act, section key, status)
    latency_ms: int
    generation_ms: int | None = None
    model: str | None = None
    invalid_markers: int = 0
    retrieved: dict[str, int] = field(default_factory=dict)
    gold_retrieved: bool | None = None  # a gold section among the passages; None for B0
    error: str | None = None
    translation: str | None = None  # the question in English, when it was translated (#281)
    model_calls: list[dict[str, Any]] = field(default_factory=list)
    gate_state: str | None = None
    execution_outcome: str | None = None
    statute_in_passages: int | None = None
    judgment_in_passages: int | None = None
    graph_trace: dict[str, Any] | None = None
    passage_ids: list[str] = field(default_factory=list)


def score(row: dict[str, Any], outcome: Outcome) -> dict[str, Any]:
    """Score one question (FR-EVAL-6).

    - ``correct``: an answerable row is correct when the answer cites a gold section; an
      unanswerable row is correct when the system said "not supported".
    - ``not_supported_correct``: the system answered exactly when the row is answerable.
    - ``unflagged_incorrect``: citations that miss the gold (every citation on an unanswerable
      row) but came out ``verified``. B0 has no trust layer, so all its incorrect citations
      count. A non-gold citation can still be a fair one, so this is an upper bound.
    """
    gold = gold_keys(row)
    cited = [Cited(a, s, st, (a, s) in gold) for a, s, st in outcome.cited]
    extra: dict[str, Any] = {}
    if outcome.translation is not None:
        extra["translation"] = outcome.translation
    if outcome.model_calls:
        extra["model_calls"] = outcome.model_calls
    if outcome.gate_state is not None:
        extra["gate_state"] = outcome.gate_state
        extra["execution_outcome"] = outcome.execution_outcome
    if outcome.statute_in_passages is not None:
        extra["statute_in_passages"] = outcome.statute_in_passages
        extra["judgment_in_passages"] = outcome.judgment_in_passages
    if outcome.graph_trace is not None:
        extra["graph_trace"] = outcome.graph_trace
    if outcome.passage_ids:
        extra["passage_ids"] = outcome.passage_ids
    hits = {(c.act, c.section) for c in cited if c.correct}
    if outcome.error is not None:  # a failed question is wrong, never a lucky "not supported"
        correct = False
    elif row["answerable"]:
        correct = outcome.answered and bool(hits)
    else:
        correct = not outcome.answered
    unflagged = sum(1 for c in cited if not c.correct and c.status in (None, "verified"))
    return {
        "id": row["id"],
        "domain": row["domain"],
        "answerable": row["answerable"],
        "gold": sorted(f"{a} s.{s}" for a, s in gold),
        "answered": outcome.answered,
        "citations": [asdict(c) for c in cited],
        "correct": correct,
        "gold_recall": len(hits) / len(gold) if gold else None,
        "not_supported_correct": outcome.error is None and outcome.answered == row["answerable"],
        "unflagged_incorrect": unflagged,
        "gold_retrieved": outcome.gold_retrieved,
        "invalid_markers": outcome.invalid_markers,
        "retrieved": outcome.retrieved,
        "latency_ms": outcome.latency_ms,
        "generation_ms": outcome.generation_ms,
        "model": outcome.model,
        "error": outcome.error,
        **extra,
    }


def _share(values: Sequence[bool]) -> float | None:
    return round(sum(values) / len(values), 4) if values else None


def _percentile(values: Sequence[int], q: float) -> int | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(q * (len(ordered) - 1)))]


def aggregate(scores: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """The run's metrics. Questions that errored count as wrong and are also counted."""
    answerable = [s for s in scores if s["answerable"]]
    unanswerable = [s for s in scores if not s["answerable"]]
    citations = [c for s in scores for c in s["citations"]]
    recalls = [s["gold_recall"] for s in answerable if s["gold_recall"] is not None]
    latencies = [s["latency_ms"] for s in scores if s["error"] is None]
    retrieved = [s["gold_retrieved"] for s in answerable if s["gold_retrieved"] is not None]
    return {
        "questions": len(scores),
        "errors": sum(s["error"] is not None for s in scores),
        "citation_correctness": _share([s["correct"] for s in scores]),
        "citation_correctness_answerable": _share([s["correct"] for s in answerable]),
        "citation_precision": _share([c["correct"] for c in citations]),
        "gold_recall": round(statistics.fmean(recalls), 4) if recalls else None,
        "not_supported_accuracy": _share([s["not_supported_correct"] for s in scores]),
        # The decline rates leave failed questions out.
        "unanswerable_declined": _share(
            [not s["answered"] for s in unanswerable if s["error"] is None]
        ),
        "answerable_declined": _share(
            [not s["answered"] for s in answerable if s["error"] is None]
        ),
        "unflagged_incorrect": sum(s["unflagged_incorrect"] for s in scores),
        "citations": len(citations),
        "statuses": dict(Counter(c["status"] or "none" for c in citations)),
        "gold_in_passages": _share(retrieved),
        "latency_ms": {
            "mean": round(statistics.fmean(latencies)) if latencies else None,
            "p50": _percentile(latencies, 0.5),
            "p95": _percentile(latencies, 0.95),
            "max": max(latencies) if latencies else None,
        },
    }


# ── running one question ────────────────────────────────────────────────────────────────────


def _passage_key(p: Passage) -> tuple[str | None, str | None]:
    return act_of_title(p.title), section_key(p.section_id)


def question_for(
    row: dict[str, Any], allowed_providers: list[str] | None, language: str | None = None
) -> Question:
    """The row's question, in English, or in ``language`` (``ur``, ``roman_ur``) from the
    row's phrasing in that language."""
    return Question(
        request_id=uuid.uuid4(),
        question=row[PHRASINGS[language]] if language else row["question"],
        scope=Scope(user_id=EVAL_USER, account_id=EVAL_ACCOUNT),
        language=language or "en",
        law_as_of=date.fromisoformat(row["as_of"]) if row.get("as_of") else None,
        allowed_providers=allowed_providers,
    )


@dataclass
class Pipeline:
    """The dependencies one baseline needs. ``gateway`` may record its last generation call
    (``last``, as ``research.ask_cli.RecordingGateway`` does) for the generation latency."""

    engine: Any
    gateway: Any
    embedder: Any
    reranker: Any
    support_checker: Any
    config: PipelineConfig
    stale_days: int | None = None
    allowed_providers: list[str] | None = None
    language: str | None = None  # None: English; else "ur" or "roman_ur" (#281)


def run_question(row: dict[str, Any], p: Pipeline) -> Outcome:
    """Answer one row the way ``answer_question`` would, without writing anything."""
    q = question_for(row, p.allowed_providers, p.language)
    if hasattr(p.gateway, "last"):
        p.gateway.last = None
    started = time.perf_counter()
    g: Generated = generate(
        p.engine,
        q,
        gateway=p.gateway,
        embedder=p.embedder,
        reranker=p.reranker,
        support_checker=p.support_checker,
        config=p.config,
    )
    last = getattr(p.gateway, "last", None)
    generation_ms = last.latency_ms if last is not None else None
    model = g.models.get("generation")

    if p.config.retrieval == "none":
        text = answer_text(g.raw or "")
        cited: list[tuple[str | None, str | None, str | None]] = [
            (a, s, None) for a, s in mentioned_sections(text)
        ]
        return Outcome(
            answered=bool(text),
            cited=cited,
            latency_ms=round((time.perf_counter() - started) * 1000),
            generation_ms=generation_ms,
            model=model,
            translation=g.translation,
        )

    numbered = g.numbered
    by_chunk = {passage.chunk_id: passage for passage in numbered.values()}
    # A read-only connection: the checks read the corpus, and nothing is committed.
    with p.engine.connect() as conn:
        graph_statuses = (
            graph_legal_status(conn, g.found.passages, q.law_as_of)
            if p.config.graph and g.reply.answerable
            else None
        )
        verified = verify_markers(
            conn,
            g.reply,
            numbered,
            support_checker=p.support_checker,
            allowed_providers=q.allowed_providers,
            languages={},
            now=datetime.now(UTC),
            stale_days=p.stale_days,
            answer_language=g.language,
            temporal=g.temporal,
            graph_statuses=graph_statuses,
        )
        conn.rollback()
    answered = g.reply.answerable and bool(verified.citations)
    cited = []
    if answered:
        for c in verified.citations:
            passage = by_chunk.get(c.chunk_id) if c.chunk_id else None
            act, section = _passage_key(passage) if passage else (None, None)
            cited.append((act, section, c.status))
    gold = gold_keys(row)
    trace = g.found.trace()
    return Outcome(
        answered=answered,
        cited=cited,
        latency_ms=round((time.perf_counter() - started) * 1000),
        generation_ms=generation_ms,
        model=model,
        invalid_markers=verified.invalid_markers,
        retrieved={name: len(items) for name, items in trace.items()},
        gold_retrieved=any(_passage_key(x) in gold for x in g.found.passages) if gold else None,
        translation=g.translation,
        model_calls=list(g.model_calls),
        gate_state=g.gate_decision.gate_state if g.gate_decision else None,
        execution_outcome=g.gate_decision.execution_outcome if g.gate_decision else None,
        statute_in_passages=sum(1 for x in g.found.passages if x.kind in STATUTE_KINDS),
        judgment_in_passages=sum(1 for x in g.found.passages if x.kind in JUDGMENT_KINDS),
        graph_trace=g.found.graph,
        passage_ids=[str(x.chunk_id) for x in g.found.passages],
    )


def run_rows(
    rows: Iterable[dict[str, Any]],
    p: Pipeline,
    *,
    errors: tuple[type[BaseException], ...] = (),
    progress: Callable[[dict[str, Any]], None] | None = None,
) -> list[dict[str, Any]]:
    """Score every row. An exception in ``errors`` (a provider failure) marks that row as an
    error and the run goes on; anything else stops the run."""
    scores = []
    for row in rows:
        started = time.perf_counter()
        try:
            outcome = run_question(row, p)
        except errors as exc:
            outcome = Outcome(
                answered=False,
                cited=[],
                latency_ms=round((time.perf_counter() - started) * 1000),
                error=f"{type(exc).__name__}: {exc}",
            )
        scored = score(row, outcome)
        scores.append(scored)
        if progress:
            progress(scored)
    return scores


# ── the run file ────────────────────────────────────────────────────────────────────────────


def git_state() -> dict[str, Any]:
    """The code commit (PRD §11), the way corpus dumps record theirs."""
    from caseguard_ai.ingest.dump import _git

    commit = _git("rev-parse", "HEAD")
    status = _git("status", "--porcelain") if commit else None
    return {
        "commit": commit,
        "branch": _git("rev-parse", "--abbrev-ref", "HEAD") if commit else None,
        "dirty": bool(status) if status is not None else None,
    }


def testset_state(path: Path, split: str) -> dict[str, Any]:
    frozen = path.parent / FROZEN
    digest = sha256(path)
    out: dict[str, Any] = {"split": split, "file": path.name, "sha256": digest}
    if split == "heldout":
        # None: no FROZEN.sha256, so nothing proves the held-out file is the frozen one.
        out["matches_frozen"] = (
            frozen.read_text(encoding="utf-8").split()[0] == digest if frozen.exists() else None
        )
    return out


def heldout_refusal(testset: dict[str, Any]) -> str | None:
    """Why a held-out run must not start, or None. Only a file matching FROZEN.sha256 runs."""
    if testset["split"] != "heldout":
        return None
    if testset.get("matches_frozen") is None:
        return f"{FROZEN} is missing, so the held-out set can't be checked: restore it first"
    if testset["matches_frozen"] is False:
        return f"heldout.jsonl no longer matches {FROZEN}"
    return None


def corpus_state(engine: Any, label: str) -> dict[str, Any]:
    """The corpus label the run claims, and what the database actually holds."""
    from sqlalchemy import text

    out: dict[str, Any] = {"label": label}
    try:
        with engine.connect() as conn:
            meta = conn.execute(text("SELECT * FROM corpus.corpus_meta")).mappings().first()
            out["documents"] = conn.execute(
                text("SELECT count(*) FROM corpus.documents")
            ).scalar_one()
            out["chunks"] = conn.execute(text("SELECT count(*) FROM corpus.chunks")).scalar_one()
            revision = conn.execute(text("SELECT version_num FROM ai.alembic_version")).first()
    except Exception as exc:  # the file still records the label; the run decides if it can go on
        out["unavailable"] = type(exc).__name__
        # Nothing was checked, so the run can't pass for a measured one.
        out["label_mismatch"] = [f"corpus unavailable: {type(exc).__name__}: {exc}"[:300]]
        return out
    if meta is not None:
        out["meta"] = {
            k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in meta.items()
        }
    out["alembic_revision"] = revision[0] if revision else None
    out["label_mismatch"] = label_mismatch(out)
    return out


def label_mismatch(corpus: dict[str, Any]) -> list[str]:
    """How the live corpus differs from its label's pin; empty when it matches or is unpinned.
    The Alembic revision is not compared: migrations after the dump don't change the corpus."""
    pin = CORPUS_PINS.get(corpus["label"], {})
    live = {
        "chunker_version": str((corpus.get("meta") or {}).get("chunker_version")),
        "documents": str(corpus.get("documents")),
        "chunks": str(corpus.get("chunks")),
    }
    return [f"{k}={live[k]} (pin {v})" for k, v in pin.items() if live[k] != v]


def configuration(
    baseline: str,
    config: PipelineConfig,
    settings: Any,
    support_checker: Any,
    language: str | None = None,
) -> dict[str, Any]:
    """Model ids, parameters and prompt versions (FR-EVAL-4, PRD §11 "Recorded per run")."""
    models: dict[str, Any] = {
        "generation": {
            "model": settings.llm_generation_model or None,
            "provider": settings.llm_generation_provider or None,
            "base_url": settings.llm_generation_base_url or None,
            "temperature": TEMPERATURE,
            "max_tokens": settings.llm_generation_max_tokens,
        },
    }
    answer_prompt = (
        answer_v3.VERSION
        if config.evidence_gate
        else (answer_v2.VERSION if language else answer_v1.VERSION)
    )
    prompts = {"answer": answer_b0_v1.VERSION if config.retrieval == "none" else answer_prompt}
    if language and config.retrieval != "none":
        prompts["translate"] = translate_v2.VERSION
    if config.issue_extraction and config.retrieval == "hybrid":
        prompts["issue_extraction"] = issue_extract_v1.VERSION
    if config.evidence_gate and config.retrieval != "none":
        prompts["evidence_gate"] = evidence_gate_v1.VERSION
    pipeline: dict[str, Any] = {"retrieval": config.retrieval, "rerank": config.rerank}
    if config.retrieval != "none":
        models["embedding"] = {
            "model": settings.embedding_model,
            "revision": settings.embedding_revision,
        }
        models["support"] = {
            "id": getattr(support_checker, "model_id", None),
            "model": settings.support_model,
            "revision": settings.support_revision,
            "pass_threshold": settings.support_pass_threshold,
            "fail_threshold": settings.support_fail_threshold,
            "llm_fallback": settings.support_llm_fallback,
            "llm_pass_floor": settings.support_llm_pass_floor,
        }
        models["judge"] = {
            "model": settings.llm_judge_model or None,
            "provider": settings.llm_judge_provider or None,
            "max_tokens": settings.llm_judge_max_tokens,
        }
        prompts["support"] = support_v1.VERSION
        pipeline |= {
            "dense_k": hybrid.DENSE_K,
            "final_k": hybrid.FINAL_K,
            "history_turns": 0,
        }
        if config.retrieval == "hybrid":
            pipeline |= {
                "sparse_k": hybrid.SPARSE_K,
                "rrf_k": RRF_K,
                "fused_k": hybrid.FUSED_K,
                "sparse_floor": hybrid.SPARSE_FLOOR,
                "dense_floor": hybrid.DENSE_FLOOR,
                "rewrite": config.rewrite,
            }
            if config.rewrite and not config.issue_extraction:
                prompts["rewrite"] = rewrite_v1.VERSION
            if config.issue_extraction:
                pipeline["issue_extraction"] = True
            if config.split_retrieval:
                pipeline["split_retrieval"] = True
                pipeline["statute_kinds"] = list(STATUTE_KINDS)
                pipeline["calibration_source"] = config.split_config.calibration_source
            if config.evidence_gate:
                pipeline["evidence_gate"] = True
                pipeline["allow_uncalibrated_gate_fallback"] = (
                    config.allow_uncalibrated_gate_fallback
                )
            if config.graph:
                pipeline["graph"] = True
                pipeline["graph_depth"] = config.graph_depth
                pipeline["constraint_demotion"] = config.constraint_demotion
        if config.rerank:
            pipeline["fused_k"] = hybrid.FUSED_K
            models["reranker"] = {
                "model": settings.reranker_model,
                "revision": settings.reranker_revision,
            }
    return {
        "baseline": baseline,
        **({"language": language} if language else {}),
        "pipeline": pipeline,
        "models": models,
        "prompts": prompts,
        "verifier_version": VERIFIER_VERSION,
        "ragas": None,  # not run yet (#276 scope): deterministic metrics only
    }


def run_file_name(started: datetime, baseline: str, n: int = 1, language: str | None = None) -> str:
    """``20261129T100000.123456Z-B2.json``; ``-B2-roman_ur.json`` for a language run; ``-2``,
    ``-3`` … if that name is taken."""
    suffix = f"-{n}" if n > 1 else ""
    lang = f"-{language}" if language else ""
    return f"{started.strftime('%Y%m%dT%H%M%S.%fZ')}-{baseline}{lang}{suffix}.json"


def write_run(out_dir: Path, run: dict[str, Any]) -> Path:
    """Write the run to a new file after full-payload secret validation. Never overwrites."""
    out_dir.mkdir(parents=True, exist_ok=True)
    started = datetime.fromisoformat(run["started_at"])
    body = assert_no_secrets(run)
    n = 1
    while True:
        path = out_dir / run_file_name(
            started, run["config"]["baseline"], n, run["config"].get("language")
        )
        try:
            with path.open("x", encoding="utf-8", newline="\n") as f:
                f.write(body)
            return path
        except FileExistsError:
            n += 1


def build_run(
    *,
    started: datetime,
    finished: datetime,
    config: dict[str, Any],
    testset: dict[str, Any],
    corpus: dict[str, Any],
    git: dict[str, Any],
    allowed_providers: list[str] | None,
    limit: int | None,
    scores: list[dict[str, Any]],
    ids: list[str] | None = None,
    manifest_v2: dict[str, Any] | None = None,
) -> dict[str, Any]:
    observed = sorted({s["model"] for s in scores if s["model"]})
    out: dict[str, Any] = {
        "format": RUN_FORMAT,
        "started_at": started.isoformat(),
        "finished_at": finished.isoformat(),
        "config": config | {"observed_generation_models": observed},
        "testset": testset | {"questions": len(scores), "limit": limit, "ids": ids},
        "corpus": corpus,
        "code": git,
        "allowed_providers": allowed_providers,
        "stored_traces": False,
        "metrics": aggregate(scores),
        "questions": scores,
    }
    if manifest_v2 is not None:
        out["manifest_v2"] = manifest_v2
    return out


# ── compare ─────────────────────────────────────────────────────────────────────────────────

COLUMNS: tuple[tuple[str, str], ...] = (
    ("citation_correctness", "correct"),
    ("citation_precision", "precision"),
    ("gold_recall", "recall"),
    ("not_supported_accuracy", "not-supp"),
    ("unanswerable_declined", "unans-decl"),
    ("unflagged_incorrect", "unflagged"),
    ("gold_in_passages", "gold-in-ctx"),
)


def _cell(value: Any) -> str:
    if value is None:
        return "-"
    if isinstance(value, float):
        return f"{value:.3f}"
    return str(value)


def compare(runs: Sequence[dict[str, Any]], names: Sequence[str]) -> str:
    header = [
        "run",
        "base",
        "split",
        "n",
        *(label for _, label in COLUMNS),
        "p50 ms",
        "p95 ms",
        "lang",
    ]
    rows = [header]
    for name, run in zip(names, runs, strict=True):
        m = run["metrics"]
        rows.append(
            [
                name,
                run["config"]["baseline"],
                run["testset"]["split"],
                str(m["questions"]),
                *(_cell(m.get(key)) for key, _ in COLUMNS),
                _cell(m["latency_ms"]["p50"]),
                _cell(m["latency_ms"]["p95"]),
                run["config"].get("language") or "en",
            ]
        )
    widths = [max(len(r[i]) for r in rows) for i in range(len(header))]
    lines = ["  ".join(c.ljust(w) for c, w in zip(r, widths, strict=True)) for r in rows]
    commits = {run["code"].get("commit") for run in runs}
    corpora = {run["corpus"].get("label") for run in runs}
    hashes = {run["testset"]["sha256"] for run in runs}
    for what, values in (("commits", commits), ("corpora", corpora), ("test set files", hashes)):
        if len(values) > 1:
            lines.append(f"note: the runs differ in {what}: {', '.join(map(str, sorted(values)))}")
    return "\n".join(lines)


def cited_set(scored: dict[str, Any]) -> set[tuple[str, str]]:
    """The {act, section} pairs a scored question cites; citations with no act are left out."""
    return {(c["act"], c["section"]) for c in scored["citations"] if c["act"] and c["section"]}


def compare_languages(english: dict[str, Any], other: dict[str, Any]) -> dict[str, Any]:
    """FR-LANG-1: for each question of ``other`` (an Urdu or Roman-Urdu run), whether its
    cited {act, section} set equals the English run's for the same row. A row that errored in
    either run, or is missing from the English run, is reported but not counted."""
    by_id = {s["id"]: s for s in english["questions"]}
    rows: list[dict[str, Any]] = []
    for s in other["questions"]:
        en = by_id.get(s["id"])
        row: dict[str, Any] = {"id": s["id"], "cited": sorted(map(list, cited_set(s)))}
        if en is None:
            row["status"] = "not in the English run"
        elif en["error"] or s["error"]:
            row["status"] = "error"
            row["english"] = sorted(map(list, cited_set(en)))
        else:
            row["english"] = sorted(map(list, cited_set(en)))
            row["match"] = cited_set(en) == cited_set(s)
            row["status"] = "match" if row["match"] else "differs"
        rows.append(row)
    compared = [r for r in rows if "match" in r]
    notes = []
    for what, a, b in (
        ("baselines", english["config"]["baseline"], other["config"]["baseline"]),
        ("commits", english["code"].get("commit"), other["code"].get("commit")),
        ("corpora", english["corpus"].get("label"), other["corpus"].get("label")),
    ):
        if a != b:
            notes.append(f"the runs differ in {what}: {a} vs {b}")
    if english["config"].get("language"):
        notes.append(f"the first run is not English: {english['config']['language']}")
    return {
        "language": other["config"].get("language") or "en",
        "rows": rows,
        "compared": len(compared),
        "matched": sum(r["match"] for r in compared),
        "match_rate": _share([r["match"] for r in compared]),
        "notes": notes,
    }


def _pairs(pairs: Sequence[Sequence[str]]) -> str:
    return ", ".join(f"{a} s.{s}" for a, s in pairs) or "-"


def format_languages(result: dict[str, Any]) -> str:
    lines = [f"FR-LANG-1: {result['language']} vs en"]
    for r in result["rows"]:
        english = _pairs(r["english"]) if "english" in r else "-"
        lines.append(
            f"{r['status']:<8} {r['id']}  en={english}  {result['language']}={_pairs(r['cited'])}"
        )
    rate = _cell(result["match_rate"])
    lines.append(f"matched {result['matched']}/{result['compared']} ({rate})")
    lines += [f"note: {n}" for n in result["notes"]]
    return "\n".join(lines)


# ── the CLI ─────────────────────────────────────────────────────────────────────────────────


def load_rows(heldout: bool, root: Path = TESTSET_ROOT) -> tuple[Path, list[dict[str, Any]]]:
    path = root / ("heldout.jsonl" if heldout else "dev.jsonl")
    rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]
    return path, rows


def _positive(value: str) -> int:
    try:
        n = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a whole number: {value}") from None
    if n < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return n


def _ids(value: str) -> list[str]:
    ids = list(dict.fromkeys(v.strip() for v in value.split(",") if v.strip()))
    if not ids:
        raise argparse.ArgumentTypeError("at least one question id")
    return ids


def _providers(value: str) -> list[str]:
    ids = [v.strip() for v in value.split(",") if v.strip()]
    if not ids:
        raise argparse.ArgumentTypeError("at least one provider id")
    return ids


def _build_pipeline(config: PipelineConfig, providers: list[str] | None) -> tuple[Pipeline, Any]:
    """The real dependencies, loading only the models this baseline uses."""
    from caseguard_ai.api import deps
    from caseguard_ai.config import get_settings
    from caseguard_ai.ingest.embedder import HashEmbedder
    from caseguard_ai.research.ask_cli import build_gateway
    from caseguard_ai.retrieval.reranker import OverlapReranker
    from caseguard_ai.trust.support import StubSupportChecker

    settings = get_settings()
    retrieves = config.retrieval != "none"
    pipeline = Pipeline(
        engine=deps.get_engine(),
        gateway=build_gateway(settings),
        # Placeholders are never called: B0 retrieves and checks nothing, B1 reranks nothing.
        embedder=deps.get_embedder() if retrieves else HashEmbedder(),
        reranker=deps.get_reranker() if retrieves and config.rerank else OverlapReranker(),
        support_checker=deps.get_support_checker() if retrieves else StubSupportChecker(),
        config=config,
        stale_days=settings.trust_stale_days,
        allowed_providers=providers,
    )
    return pipeline, settings


def _progress(scored: dict[str, Any]) -> None:
    mark = "ERR " if scored["error"] else ("ok  " if scored["correct"] else "miss")
    cited = ", ".join(f"{c['act']} s.{c['section']}" for c in scored["citations"]) or "-"
    print(
        f"{mark} {scored['id']}  {scored['latency_ms']:>6} ms  gold={','.join(scored['gold']) or '-'}"
        f"  cited={cited}",
        file=sys.stderr,
    )


def _fail(message: str, written: Sequence[Path]) -> int:
    """A run that stops: the reason, and which run files earlier baselines already wrote."""
    print(f"FAIL  {message}", file=sys.stderr)
    if written:
        print("already written before the failure:", file=sys.stderr)
        for path in written:
            print(f"  {path}", file=sys.stderr)
    return 2


def cmd_run(
    args: argparse.Namespace,
    *,
    build: Callable[[PipelineConfig, list[str] | None], tuple[Pipeline, Any]] | None = None,
    root: Path = TESTSET_ROOT,
) -> int:
    from sqlalchemy.exc import OperationalError

    from caseguard_ai.gateway.client import GatewayError, NoProviderError
    from caseguard_ai.retrieval.guard import CorpusNotReady, EmbeddingMismatch

    build = build or _build_pipeline
    dataset_arg = getattr(args, "dataset", None)
    if dataset_arg:
        path = Path(dataset_arg)
        if not path.is_file():
            path = REPO / dataset_arg
        rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]
        split_name = path.stem
    else:
        path, rows = load_rows(args.heldout, root)
        split_name = "heldout" if args.heldout else "dev"
    language = getattr(args, "language", None)
    ids = getattr(args, "ids", None)
    if ids:
        unknown = sorted(set(ids) - {r["id"] for r in rows})
        if unknown:
            return _fail(f"no such question in {path.name}: {', '.join(unknown)}", [])
        rows = [r for r in rows if r["id"] in ids]
    if language:
        rows = [r for r in rows if r.get(PHRASINGS[language])]
    if args.limit is not None:
        rows = rows[: args.limit]
    testset = testset_state(path, split_name)
    refusal = heldout_refusal(testset)
    if refusal:
        return _fail(refusal, [])
    names = list(CORE_BASELINES) if args.baseline == "all" else [args.baseline]
    code = git_state()
    written: list[Path] = []
    for name in names:
        config = BASELINES[name]
        if args.rewrite is not None and config.retrieval == "hybrid":
            config = dataclasses.replace(config, rewrite=args.rewrite == "on")
        g_depth = getattr(args, "graph_depth", None)
        if g_depth is not None and config.graph:
            config = dataclasses.replace(config, graph_depth=g_depth)
        c_dem = getattr(args, "constraint_demotion", None)
        if c_dem is not None and config.graph:
            config = dataclasses.replace(config, constraint_demotion=c_dem)
        pipeline, settings = build(config, args.providers)
        pipeline.language = language
        corpus = corpus_state(pipeline.engine, args.corpus_label)
        if corpus.get("label_mismatch"):
            print(
                f"warning: the database doesn't hold {args.corpus_label}: "
                f"{'; '.join(corpus['label_mismatch'])}. Restore it with pnpm data:pull -- "
                f"--dump {args.corpus_label}, or pass --corpus-label for what you have. The run "
                "file records the mismatch.",
                file=sys.stderr,
            )
        started = datetime.now(UTC)
        asked = f" in {language}" if language else ""
        print(
            f"{name} ({config.label}) on {path.name}{asked}: {len(rows)} questions",
            file=sys.stderr,
        )
        try:
            scores = run_rows(rows, pipeline, errors=(GatewayError,), progress=_progress)
        except NoProviderError as exc:
            return _fail(
                f"{name}: no generation provider: {exc}. Set LLM_GENERATION_* in .env.", written
            )
        except (CorpusNotReady, EmbeddingMismatch) as exc:
            return _fail(f"{name}: the corpus is not ready ({type(exc).__name__}): {exc}", written)
        except OperationalError:
            return _fail(f"{name}: the database is unavailable: run pnpm db:up.", written)
        finally:
            pipeline.gateway.close()
        run = build_run(
            started=started,
            finished=datetime.now(UTC),
            config=configuration(
                name, config, settings, pipeline.support_checker, language=language
            ),
            testset=testset,
            corpus=corpus,
            git=code,
            allowed_providers=args.providers,
            limit=args.limit,
            scores=scores,
            ids=ids,
            manifest_v2=build_manifest_v2_section(
                settings=settings,
                config=config,
                support_checker=pipeline.support_checker,
                scores=scores,
            ),
        )
        out = write_run(Path(args.out), run)
        written.append(out)
        print(compare([run], [out.name]))
        print(f"wrote {out}")
    return 0


def cmd_compare(args: argparse.Namespace) -> int:
    # `pnpm eval:run` runs from services/ai, so a path is also tried from the repo root.
    paths = [Path(p) if Path(p).exists() else REPO / p for p in args.runs]
    missing = [p for p, resolved in zip(args.runs, paths, strict=True) if not resolved.is_file()]
    if missing:
        for p in missing:
            print(f"no such run file: {p}", file=sys.stderr)
        return 1
    if not paths:
        paths = sorted(Path(args.out).glob("*.json"))
    if not paths:
        print("no run files to compare", file=sys.stderr)
        return 1
    try:
        runs = [json.loads(p.read_text(encoding="utf-8")) for p in paths]
    except (OSError, ValueError) as exc:
        print(f"not a run file: {exc}", file=sys.stderr)
        return 1
    print(compare(runs, [p.name for p in paths]))
    return 0


def _load_run(path: str) -> dict[str, Any] | None:
    resolved = Path(path) if Path(path).exists() else REPO / path
    if not resolved.is_file():
        print(f"no such run file: {path}", file=sys.stderr)
        return None
    try:
        run: dict[str, Any] = json.loads(resolved.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"not a run file: {exc}", file=sys.stderr)
        return None
    return run


def cmd_compare_lang(args: argparse.Namespace) -> int:
    english, other = _load_run(args.english), _load_run(args.other)
    if english is None or other is None:
        return 1
    print(format_languages(compare_languages(english, other)))
    return 0


def parse_args(argv: list[str]) -> argparse.Namespace:
    argv = [a for a in argv if a != "--"]  # `pnpm eval:run -- ...` forwards the `--`
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--out", default=str(RUNS), help="the run files' folder (eval/runs)")
    if argv[:1] == ["compare"]:
        parser.add_argument("command")
        parser.add_argument("runs", nargs="*", help="run files (default: every one in --out)")
        return parser.parse_args(argv)
    if argv[:1] == ["compare-lang"]:
        parser.add_argument("command")
        parser.add_argument("english", help="the English run file")
        parser.add_argument("other", help="the Urdu or Roman-Urdu run of the same baseline")
        return parser.parse_args(argv)
    parser.add_argument("--baseline", choices=[*BASELINES, "all"], default="B2")
    parser.add_argument(
        "--limit", type=_positive, default=None, help="only the first N questions (N >= 1)"
    )
    parser.add_argument(
        "--ids",
        type=_ids,
        default=None,
        help="only these question ids, comma-separated (applied before --language and --limit)",
    )
    parser.add_argument(
        "--heldout",
        action="store_true",
        help="run the frozen held-out set instead of dev (measured runs only, PRD §11)",
    )
    parser.add_argument(
        "--providers",
        type=_providers,
        default=None,
        help="comma-separated allow-list of provider ids (default: local providers only, SEC-11)",
    )
    parser.add_argument(
        "--corpus-label",
        default=CORPUS_LABEL,
        help=f"the corpus snapshot restored for this run (default {CORPUS_LABEL})",
    )
    parser.add_argument(
        "--language",
        choices=list(PHRASINGS),
        default=None,
        help="ask the rows that have this phrasing in Urdu (ur) or Roman Urdu (roman_ur)",
    )
    parser.add_argument(
        "--rewrite",
        choices=["on", "off"],
        default=None,
        help="hybrid baselines: also search the statute-vocabulary rewrite (#303); "
        "default: as the baseline is configured",
    )
    parser.add_argument(
        "--dataset",
        default=None,
        help="optional path to an alternative JSONL benchmark (e.g. eval/incidents_dev.jsonl)",
    )
    parser.add_argument(
        "--graph-depth",
        type=int,
        choices=[1, 2],
        default=None,
        help="graph expansion depth (1 or 2) when baseline has graph enabled",
    )
    parser.add_argument(
        "--constraint-demotion",
        type=float,
        default=None,
        help="experimental constraint demotion for verified overruled/repealed authorities (default 0.0)",
    )
    args = parser.parse_args(argv)
    args.command = "run"
    return args


def main(argv: list[str] | None = None) -> int:
    import structlog

    args = parse_args(sys.argv[1:] if argv is None else argv)
    if args.command == "compare":
        return cmd_compare(args)
    if args.command == "compare-lang":
        return cmd_compare_lang(args)
    # Log lines go to stderr so stdout stays the summary.
    structlog.configure(logger_factory=structlog.PrintLoggerFactory(file=sys.stderr))
    return cmd_run(args)


if __name__ == "__main__":
    raise SystemExit(main())
