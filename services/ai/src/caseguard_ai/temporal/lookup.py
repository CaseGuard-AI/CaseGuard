"""The curated history of every cited statute section, for one answer (#283, PRD §10.4).

``coverage_for`` takes an answer's retrieved passages and returns, for each statute passage
(keyed by chunk id), what ``store.as_of`` knows about its section on the answer's "law as of"
date, or today when the question gave none. Judgment and case passages get nothing.

It reads a fixed number of queries per answer, however many passages there are: the code →
statute mapping (``graph.build.statute_ids``, the one the graph uses), the curated acts'
principal documents for statutes outside that list, then every version and every event of the
cited sections. Each section is then resolved in memory by ``store.resolve``.

Section ids are compared without case or dashes ("489-F" = "489F"), as ``eval`` compares them.
A statute whose act is unknown is ``not_curated``: current text only (FR-TEMP-6).
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy import Connection, text

from caseguard_ai.graph.build import statute_ids
from caseguard_ai.graph.citations import CODES, Code
from caseguard_ai.retrieval.hybrid import CORPUS, Passage
from caseguard_ai.temporal.store import (
    NOT_CURATED_MESSAGE,
    AsOf,
    EventRecord,
    VersionRecord,
    resolve,
)

# A curated act outside graph.citations.CODES is found by its principal document, which the
# loader resolved from the curation file's exact title (store._DOCUMENT).
_CURATED_DOCUMENTS = text(
    """
    SELECT DISTINCT ON (source_document_id) source_document_id, act_code
      FROM corpus.section_versions
     WHERE source_document_id = ANY(CAST(:ids AS uuid[]))
     ORDER BY source_document_id, act_code
    """
)

_VERSIONS = text(
    """
    SELECT act_code, section_id, heading, text, valid_from, valid_to, is_current, recorded_at,
           verification_status, last_verified_on, source_url
      FROM corpus.section_versions
     WHERE act_code = ANY(CAST(:acts AS text[]))
       AND upper(replace(section_id, '-', '')) = ANY(CAST(:sections AS text[]))
     ORDER BY act_code, section_id, valid_from
    """
)

_EVENTS = text(
    """
    SELECT act_code, section_id, event_key, change_type, amending_act_title, commencement_date,
           source_url, needs_confirmation, human_confirmed, verification_status
      FROM corpus.amendment_events
     WHERE act_code = ANY(CAST(:acts AS text[]))
       AND upper(replace(section_id, '-', '')) = ANY(CAST(:sections AS text[]))
     ORDER BY act_code, section_id, commencement_date NULLS LAST, event_key
    """
)


def section_key(section_id: str) -> str:
    return section_id.upper().replace("-", "")


@dataclass(frozen=True)
class Coverage:
    """One cited statute section on one date: the lookup's answer and what it means here."""

    as_of: AsOf
    law_as_of: date | None  # the question's date; None means "today"

    @property
    def curated(self) -> bool:
        return self.as_of.status != "not_curated"

    @property
    def historical(self) -> bool:
        """The version in force on the date is not the current one, so its text replaces the
        passage's (current) text. Only then is anything labelled historical (FR-TEMP-6)."""
        return self.as_of.historical

    def block(self) -> dict[str, Any]:
        """The citation's ``temporal`` (ai.v1 CitationTemporal)."""
        a = self.as_of
        out: dict[str, Any] = {
            "status": a.status,
            "curated": self.curated,
            "historical": self.historical,
        }
        if self.law_as_of is not None:
            out["asOf"] = self.law_as_of.isoformat()
        if a.version is not None:
            out["validFrom"] = a.version.valid_from.isoformat()
            if a.version.valid_to is not None:
                out["validTo"] = a.version.valid_to.isoformat()
        if a.coverage_from is not None:
            out["coverageFrom"] = a.coverage_from.isoformat()
        out["amendmentsSince"] = [_amendment(e) for e in a.amendments_since]
        out["message"] = a.message
        return out

    def trace(self, chunk_id: uuid.UUID) -> dict[str, Any]:
        """What the answer trace keeps (ids, dates and the outcome, no text)."""
        out: dict[str, Any] = {
            "chunkId": str(chunk_id),
            "act": self.as_of.act_code,
            "section": self.as_of.section_id,
            "on": self.as_of.on.isoformat(),
            "status": self.as_of.status,
            "historical": self.historical,
        }
        if self.as_of.version is not None:
            out["validFrom"] = self.as_of.version.valid_from.isoformat()
        if self.as_of.amendments_since:
            out["amendmentsSince"] = [e.event_key for e in self.as_of.amendments_since]
        return out


def _amendment(e: EventRecord) -> dict[str, Any]:
    out: dict[str, Any] = {"changeType": e.change_type, "amendingActTitle": e.amending_act_title}
    if e.commencement_date is not None:
        out["commencementDate"] = e.commencement_date.isoformat()
    out["sourceUrl"] = e.source_url
    return out


def _act_codes(
    conn: Connection, doc_ids: set[uuid.UUID], codes: Iterable[Code]
) -> dict[uuid.UUID, str]:
    acts = {doc: code for code, doc in statute_ids(conn, codes).items() if doc in doc_ids}
    rest = [str(d) for d in doc_ids - set(acts)]
    if rest:
        for r in conn.execute(_CURATED_DOCUMENTS, {"ids": rest}):
            acts[r.source_document_id] = r.act_code
    return acts


def coverage_for(
    conn: Connection,
    passages: Sequence[Passage],
    law_as_of: date | None,
    today: date | None = None,
    codes: Iterable[Code] = CODES,
) -> dict[uuid.UUID, Coverage]:
    """Each statute passage's section on ``law_as_of`` (or ``today``), by chunk id."""
    statutes = [p for p in passages if p.origin == CORPUS and p.kind == "statute" and p.section_id]
    if not statutes:
        return {}
    today = today or date.today()
    on = law_as_of or today
    acts = _act_codes(conn, {p.document_id for p in statutes}, codes)
    wanted = {acts[p.document_id] for p in statutes if p.document_id in acts}
    sections = sorted({section_key(p.section_id or "") for p in statutes})
    versions: dict[tuple[str, str], list[VersionRecord]] = defaultdict(list)
    events: dict[tuple[str, str], list[EventRecord]] = defaultdict(list)
    curated_ids: dict[tuple[str, str], str] = {}
    if wanted:
        params = {"acts": sorted(wanted), "sections": sections}
        for r in conn.execute(_VERSIONS, params).mappings():
            key = (r["act_code"], section_key(r["section_id"]))
            curated_ids.setdefault(key, r["section_id"])
            fields = {k: v for k, v in r.items() if k not in ("act_code", "section_id")}
            versions[key].append(VersionRecord(**fields))
        for r in conn.execute(_EVENTS, params).mappings():
            key = (r["act_code"], section_key(r["section_id"]))
            curated_ids.setdefault(key, r["section_id"])
            fields = {k: v for k, v in r.items() if k not in ("act_code", "section_id")}
            events[key].append(EventRecord(**fields))
    out: dict[uuid.UUID, Coverage] = {}
    for p in statutes:
        section = p.section_id or ""
        act = acts.get(p.document_id)
        if act is None:  # a statute no curation names: nothing is known of its history
            result = AsOf(
                status="not_curated",
                act_code=p.title or "",
                section_id=section,
                on=on,
                message=NOT_CURATED_MESSAGE,
            )
        else:
            key = (act, section_key(section))
            result = resolve(
                act,
                curated_ids.get(key, section),
                on,
                versions.get(key, []),
                events.get(key, []),
                today,
            )
        out[p.chunk_id] = Coverage(result, law_as_of)
    return out
