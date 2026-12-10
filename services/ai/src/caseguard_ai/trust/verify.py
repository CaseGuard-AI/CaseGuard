"""Check one cited passage and build the citation the trust store keeps (PRD §7.1, FR-TRUST-10).

Shared by research (#20) and drafting (#212), so every module runs the same checks in the same
order and writes into the one store:

    existence (deterministic) → support (only if existence passed, FR-TRUST-9)
      → source flags → status (``decide``) → ``NewCitation``

``verify_markers`` walks a parsed model reply: each ``[[p:N]]`` marker becomes ``[[c:<id>]]``
for the citation built from passage N. A marker for a passage the model was never shown cannot
be attributed to any source, so it is removed and counted.

An Urdu or Roman-Urdu answer (answer-v2, #281, PRD §8.3 step 5) is checked on its English
claim text: the support check reads a marker's English gloss when the reply gave one, and the
user-language claim otherwise (the NLI model is multilingual). The stored claim, like the
displayed answer, stays in the user's language; ``checks.claim_language`` says which text the
check read, and ``checks.claim_en`` holds the gloss it read.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import Connection, Engine, text

from caseguard_ai.research.parse import Reply
from caseguard_ai.research.store import GRAPH_PROVENANCE_KEY, TEMPORAL_KEY, NewCitation
from caseguard_ai.retrieval.hybrid import CORPUS, Passage
from caseguard_ai.trust import existence
from caseguard_ai.trust.status import VERIFIER_VERSION, Support, decide, source_flags
from caseguard_ai.trust.support import SupportChecker, SupportResult


def passage_heading(p: Passage) -> str:
    """How a passage is introduced to the model, after its ``[p:N]`` number."""
    parts = [p.title or "Case document", p.locator or ""]
    heading = " — ".join(x for x in parts if x)
    return heading + (" (head-note only)" if p.headnote_only else "")


def quote_languages(engine: Engine, passages: list[Passage]) -> dict[uuid.UUID, str]:
    """The language of each cited corpus source, for the quote (FR-RES-10)."""
    ids = [p.document_id for p in passages if p.origin == CORPUS]
    if not ids:
        return {}
    with engine.connect() as conn:
        rows = conn.execute(
            text("SELECT id, language FROM corpus.documents WHERE id = ANY(:ids)"), {"ids": ids}
        )
        return {r.id: r.language for r in rows}


def tidy(answer: str) -> str:
    """Spaces left where a dropped marker was: no double spaces, none before punctuation."""
    answer = re.sub(r"[ \t]{2,}", " ", answer)
    return re.sub(r"[ \t]+([.,;:])", r"\1", answer).strip()


def verify_citation(
    conn: Connection,
    passage: Passage,
    quote: str | None,
    claim: str,
    *,
    support_checker: SupportChecker,
    allowed_providers: list[str] | None,
    quote_language: str | None,
    now: datetime,
    stale_days: int | None,
    support_claim: str | None = None,
    claim_language: str | None = None,
    temporal: Mapping[str, Any] | None = None,
    graph_status: Any | None = None,
) -> NewCitation:
    """Run the checks for one claim citing one passage, and build its stored citation.

    ``support_claim`` is the text the support check reads instead of ``claim`` (the English
    gloss of an Urdu claim); ``claim_language`` is recorded in the checks when given.
    ``temporal`` is the statute section's as-of block (``temporal.lookup``, #283): it decides
    the currency check (§7.1 step 3), adds ``amended_since`` when the section changed after the
    date and the blocking ``repealed`` when it was not in force on it, and is stored in the verification's checks (``TEMPORAL_KEY``)."""
    checked = existence.check(conn, passage, quote)
    # Support runs only after existence passed (FR-TRUST-9): a model never sees, and never
    # rescues, a citation the deterministic check already failed.
    supported: SupportResult | None = None
    if checked.passed:
        supported = support_checker.check(
            support_claim or claim,
            checked.span or passage.text,
            allowed_providers=allowed_providers,
        )
    support: Support = supported.verdict if supported else "not_run"
    flags = source_flags(
        headnote_only=passage.headnote_only,
        third_party=passage.third_party,
        # Case passages are the user's own material: never stale.
        retrieved_at=passage.retrieved_at,
        now=now,
        stale_days=stale_days if passage.origin == CORPUS else None,
    )
    currency = "unknown"
    if temporal is not None:
        if temporal.get("amendmentsSince"):
            flags.append("amended_since")
        if temporal.get("status") == "not_in_force":
            # Not in force on the date (repealed or not yet enacted): blocking (PRD §7, #296).
            flags.append("repealed")
        if temporal.get("historical"):
            currency = "historical"
        elif temporal.get("status") == "in_force":
            currency = "current"
    if graph_status is not None:
        for flag in graph_status.all_flags:
            if flag not in flags:
                flags.append(flag)
    checks: dict[str, Any] = {
        "existence": "pass" if checked.passed else "fail",
        "support": support,
        "currency": currency,
        "existence_reason": checked.reason,
    }
    if supported is not None:
        checks["support_method"] = supported.method
        if supported.score is not None:
            checks["support_score"] = supported.score
        if supported.judge_verdict is not None:
            checks["judge_verdict"] = supported.judge_verdict
    if claim_language is not None:
        checks["claim_language"] = claim_language
        if support_claim:
            checks["claim_en"] = support_claim
    if temporal is not None:
        # Stored with the verification; research.store reads it back as Citation.temporal.
        checks[TEMPORAL_KEY] = dict(temporal)
    if passage.graph_provenance is not None:
        checks[GRAPH_PROVENANCE_KEY] = dict(passage.graph_provenance)
    if graph_status is not None and (
        graph_status.authoritative_edges or graph_status.informational_edges
    ):
        checks["graph_status"] = {
            "authoritative": list(graph_status.authoritative_edges),
            "informational": list(graph_status.informational_edges),
        }
    return NewCitation(
        id=uuid.uuid4(),
        source_id=passage.document_id,
        chunk_id=passage.chunk_id,
        claim=claim,
        locator=passage.locator,
        quote=checked.span,
        quote_language=quote_language,
        status=decide("pass" if checked.passed else "fail", support, flags),
        flags=flags,
        checks=checks,
        verifier_version=VERIFIER_VERSION,
    )


@dataclass(frozen=True)
class Verified:
    text: str  # the reply text with [[c:<id>]] markers, before tidying
    citations: list[NewCitation]
    invalid_markers: int


def verify_markers(
    conn: Connection,
    reply: Reply,
    numbered: Mapping[int, Passage],
    *,
    support_checker: SupportChecker,
    allowed_providers: list[str] | None,
    languages: Mapping[uuid.UUID, str],
    now: datetime,
    stale_days: int | None,
    answer_language: str | None = None,
    temporal: Mapping[uuid.UUID, Mapping[str, Any]] | None = None,
    graph_statuses: Mapping[uuid.UUID, Any] | None = None,
) -> Verified:
    """Check every marker of ``reply`` against the passages the model was shown.

    With ``answer_language`` set to ``ur`` or ``roman_ur``, a marker's English gloss is the
    claim the support check reads, when there is one, and each citation records
    ``checks.claim_language`` ("en" for the gloss, else the answer language). Without it, or
    for "en", nothing changes. ``temporal`` maps a statute passage's chunk id to its as-of
    block, which each citation of that passage carries."""
    localised = answer_language is not None and answer_language != "en"
    new: list[NewCitation] = []
    pieces: list[str] = []
    cursor = 0
    invalid = 0
    for marker in reply.markers:
        pieces.append(reply.text[cursor : marker.start])
        cursor = marker.end
        passage = numbered.get(marker.passage)
        if passage is None:
            invalid += 1
            continue
        gloss = marker.gloss if localised else None
        citation = verify_citation(
            conn,
            passage,
            reply.quotes.get(marker.passage),
            marker.claim or reply.text.strip()[:500],
            support_checker=support_checker,
            allowed_providers=allowed_providers,
            quote_language=languages.get(passage.document_id),
            now=now,
            stale_days=stale_days,
            support_claim=gloss,
            claim_language=("en" if gloss else answer_language) if localised else None,
            temporal=(temporal or {}).get(passage.chunk_id),
            graph_status=(graph_statuses or {}).get(passage.chunk_id),
        )
        new.append(citation)
        pieces.append(f"[[c:{citation.id}]]")
    pieces.append(reply.text[cursor:])
    return Verified("".join(pieces), new, invalid)
