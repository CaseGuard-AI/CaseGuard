"""Write curated histories to the database, and answer "which text was in force on D?".

``load`` upserts validated ``Act``s into ``corpus.amendment_events`` and
``corpus.section_versions`` in one transaction. It is idempotent: a re-run of an unchanged file
changes nothing. It never deletes a version (FR-TEMP-1; a trigger refuses it anyway): a file that
no longer lists a version already in the database is refused. Events are not versions: one that
left the file is removed, and its amendment edge goes with the next graph build.

``as_of`` answers FR-TEMP-5 and FR-TEMP-6. It returns the version in force on a date with its
validity period and the amendments since, or says plainly that the section is not curated, that
the date is before the recorded history, or that no text was in force. It never returns the
current text for a date the history does not cover.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Literal

from sqlalchemy import Connection, Engine, text

from caseguard_ai.temporal.curation import Act, CurationError

NOT_CURATED_MESSAGE = "current text only; historical versions not recorded"  # PRD §10.4

Status = Literal["in_force", "not_curated", "before_coverage", "not_in_force"]


@dataclass
class LoadReport:
    acts: int = 0
    events_inserted: int = 0
    events_updated: int = 0
    events_removed: int = 0
    versions_inserted: int = 0
    versions_updated: int = 0

    @property
    def changed(self) -> int:
        return (
            self.events_inserted
            + self.events_updated
            + self.events_removed
            + self.versions_inserted
            + self.versions_updated
        )

    def line(self) -> str:
        return (
            f"temporal: {self.acts} act(s); events {self.events_inserted} added, "
            f"{self.events_updated} updated, {self.events_removed} removed; versions "
            f"{self.versions_inserted} added, {self.versions_updated} updated"
        )


# The title matches case-insensitively; among repeats the shortest stored title wins (the
# principal act, not a reprint), then the id, so the choice is stable across runs.
_DOCUMENT = text(
    """
    SELECT id FROM corpus.documents
     WHERE kind = 'statute' AND lower(title) = lower(:title)
     ORDER BY length(title), id LIMIT 1
    """
)

_KNOWN_VERSIONS = text(
    "SELECT section_id, valid_from FROM corpus.section_versions WHERE act_code = :act"
)

_EVENT_COLUMNS = (
    "section_id, change_type, amending_act_title, amending_document_id, commencement_date, "
    "source_url, extraction_method, needs_confirmation, human_confirmed, verification_status, "
    "last_verified_on, provenance"
)
_EXCLUDED_EVENT = ", ".join(f"EXCLUDED.{c.strip()}" for c in _EVENT_COLUMNS.split(","))
_OWN_EVENT = ", ".join(f"amendment_events.{c.strip()}" for c in _EVENT_COLUMNS.split(","))

_UPSERT_EVENT = text(
    f"""
    INSERT INTO corpus.amendment_events (act_code, event_key, {_EVENT_COLUMNS})
    VALUES (:act_code, :event_key, :section_id, :change_type, :amending_act_title,
            :amending_document_id, :commencement_date, :source_url, :extraction_method,
            :needs_confirmation, :human_confirmed, :verification_status, :last_verified_on,
            CAST(:provenance AS jsonb))
    ON CONFLICT ON CONSTRAINT amendment_events_act_event_key DO UPDATE
       SET ({_EVENT_COLUMNS}) = ({_EXCLUDED_EVENT}), updated_at = now()
     WHERE ({_OWN_EVENT}) IS DISTINCT FROM ({_EXCLUDED_EVENT})
    RETURNING (xmax = 0) AS inserted
    """  # noqa: S608 - fixed column lists, no input
)

_REMOVE_EVENTS = text(
    "DELETE FROM corpus.amendment_events WHERE act_code = :act AND NOT (event_key = ANY(:keys))"
)

_VERSION_COLUMNS = (
    "heading, text, valid_to, is_current, introduced_by, verification_status, "
    "last_verified_on, source_url, source_document_id, provenance"
)
_EXCLUDED_VERSION = ", ".join(f"EXCLUDED.{c.strip()}" for c in _VERSION_COLUMNS.split(","))
_OWN_VERSION = ", ".join(f"section_versions.{c.strip()}" for c in _VERSION_COLUMNS.split(","))

# recorded_at is set once, when the system first records the version, and never moves.
_UPSERT_VERSION = text(
    f"""
    INSERT INTO corpus.section_versions (act_code, section_id, valid_from, {_VERSION_COLUMNS})
    VALUES (:act_code, :section_id, :valid_from, :heading, :text, :valid_to, :is_current,
            :introduced_by, :verification_status, :last_verified_on, :source_url,
            :source_document_id, CAST(:provenance AS jsonb))
    ON CONFLICT ON CONSTRAINT section_versions_identity_key DO UPDATE
       SET ({_VERSION_COLUMNS}) = ({_EXCLUDED_VERSION}), updated_at = now()
     WHERE ({_OWN_VERSION}) IS DISTINCT FROM ({_EXCLUDED_VERSION})
    RETURNING (xmax = 0) AS inserted
    """  # noqa: S608 - fixed column lists, no input
)


def _provenance(act: Act, notes: str | None) -> str:
    value: dict[str, Any] = {"file": act.source}
    if act.curated_by:
        value["curated_by"] = act.curated_by
    if notes:
        value["notes"] = notes
    return json.dumps(value, sort_keys=True)


def _count(result: Any, report: LoadReport, kind: str) -> None:
    row = result.first()
    if row is None:
        return  # unchanged
    name = f"{kind}_{'inserted' if row.inserted else 'updated'}"
    setattr(report, name, getattr(report, name) + 1)


def _load_act(conn: Connection, act: Act, report: LoadReport) -> None:
    listed = {(sid, v.valid_from) for sid, versions in act.sections.items() for v in versions}
    missing = sorted(
        f"s. {r.section_id} from {r.valid_from}"
        for r in conn.execute(_KNOWN_VERSIONS, {"act": act.code})
        if (r.section_id, r.valid_from) not in listed
    )
    if missing:
        raise CurationError(
            act.source,
            [
                f"{m} is recorded but no longer in the file; versions are never deleted "
                "(FR-TEMP-1), so keep it (a wrong one can be corrected, see the curation doc)"
                for m in missing
            ],
        )
    principal = conn.execute(_DOCUMENT, {"title": act.title}).scalar()
    for event in act.events:
        amending = conn.execute(_DOCUMENT, {"title": event.amending_act_title}).scalar()
        result = conn.execute(
            _UPSERT_EVENT,
            {
                "act_code": act.code,
                "event_key": event.key,
                "section_id": event.section_id,
                "change_type": event.change_type,
                "amending_act_title": event.amending_act_title,
                "amending_document_id": amending,
                "commencement_date": event.commencement_date,
                "source_url": event.source_url,
                "extraction_method": event.extraction_method,
                "needs_confirmation": event.needs_confirmation,
                "human_confirmed": event.human_confirmed,
                "verification_status": event.verification_status,
                "last_verified_on": event.last_verified_on,
                "provenance": _provenance(act, event.notes),
            },
        )
        _count(result, report, "events")
    report.events_removed += conn.execute(
        _REMOVE_EVENTS, {"act": act.code, "keys": [e.key for e in act.events]}
    ).rowcount
    # Oldest first, so the version that stops being current is closed before its successor is
    # written: the one-current-version index never sees two.
    for sid, versions in act.sections.items():
        for v in versions:
            result = conn.execute(
                _UPSERT_VERSION,
                {
                    "act_code": act.code,
                    "section_id": sid,
                    "valid_from": v.valid_from,
                    "heading": v.heading,
                    "text": v.text,
                    "valid_to": v.valid_to,
                    "is_current": v.is_current,
                    "introduced_by": v.introduced_by,
                    "verification_status": v.verification_status,
                    "last_verified_on": v.last_verified_on,
                    "source_url": v.source_url,
                    "source_document_id": principal,
                    "provenance": _provenance(act, v.notes),
                },
            )
            _count(result, report, "versions")
    report.acts += 1


def load(engine: Engine, acts: Iterable[Act]) -> LoadReport:
    """Upsert every act in one transaction: all of them load, or none do."""
    acts = list(acts)
    codes = [a.code for a in acts]
    duplicates = sorted({c for c in codes if codes.count(c) > 1})
    if duplicates:
        raise CurationError(
            "load", [f"act {c} is curated in more than one file" for c in duplicates]
        )
    report = LoadReport()
    with engine.begin() as conn:
        for act in acts:
            _load_act(conn, act, report)
    return report


# ── as of a date ───────────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class VersionRecord:
    heading: str | None
    text: str
    valid_from: date
    valid_to: date | None  # exclusive; None while in force
    is_current: bool
    recorded_at: Any
    verification_status: str
    last_verified_on: date | None
    source_url: str


@dataclass(frozen=True)
class EventRecord:
    event_key: str
    change_type: str
    amending_act_title: str
    commencement_date: date | None
    source_url: str
    needs_confirmation: bool
    human_confirmed: bool
    verification_status: str


@dataclass(frozen=True)
class AsOf:
    """What the system knows about one section on one date.

    ``version`` is set only when ``status == "in_force"``. ``amendments_since`` are the recorded
    events that took effect after ``on`` and up to ``today``; ``undated_events`` have no known
    commencement, so they may or may not fall in that window.
    """

    status: Status
    act_code: str
    section_id: str
    on: date
    message: str
    version: VersionRecord | None = None
    coverage_from: date | None = None  # the earliest recorded valid_from
    amendments_since: tuple[EventRecord, ...] = field(default_factory=tuple)
    undated_events: tuple[EventRecord, ...] = field(default_factory=tuple)

    @property
    def historical(self) -> bool:
        return self.version is not None and not self.version.is_current


_VERSIONS = text(
    """
    SELECT heading, text, valid_from, valid_to, is_current, recorded_at, verification_status,
           last_verified_on, source_url
      FROM corpus.section_versions
     WHERE act_code = :act AND section_id = :section
     ORDER BY valid_from
    """
)

_EVENTS = text(
    """
    SELECT event_key, change_type, amending_act_title, commencement_date, source_url,
           needs_confirmation, human_confirmed, verification_status
      FROM corpus.amendment_events
     WHERE act_code = :act AND section_id = :section
     ORDER BY commencement_date NULLS LAST, event_key
    """
)


def as_of(
    conn: Connection, act_code: str, section_id: str, on: date, today: date | None = None
) -> AsOf:
    """The version of ``act_code`` s. ``section_id`` in force on ``on`` (FR-TEMP-5/6)."""
    key = {"act": act_code, "section": section_id}
    versions = [VersionRecord(**r._mapping) for r in conn.execute(_VERSIONS, key)]
    events = [EventRecord(**r._mapping) for r in conn.execute(_EVENTS, key)]
    return resolve(act_code, section_id, on, versions, events, today)


def resolve(
    act_code: str,
    section_id: str,
    on: date,
    versions: list[VersionRecord],
    events: list[EventRecord],
    today: date | None = None,
) -> AsOf:
    """``as_of`` over rows already read: ``versions`` oldest first, ``events`` in commencement
    order. ``temporal.lookup`` reads many sections in one query and resolves each here."""
    today = today or date.today()
    since = tuple(e for e in events if e.commencement_date and on < e.commencement_date <= today)
    undated = tuple(e for e in events if e.commencement_date is None)
    base: dict[str, Any] = {
        "act_code": act_code,
        "section_id": section_id,
        "on": on,
        "amendments_since": since,
        "undated_events": undated,
    }
    if not versions:
        return AsOf(status="not_curated", message=NOT_CURATED_MESSAGE, **base)
    earliest = versions[0].valid_from
    base["coverage_from"] = earliest
    if on < earliest:
        return AsOf(
            status="before_coverage",
            message=(
                f"no version of {act_code} s. {section_id} is recorded before {earliest}; "
                f"the text in force on {on} is not known"
            ),
            **base,
        )
    for v in versions:
        if v.valid_from <= on and (v.valid_to is None or on < v.valid_to):
            when = "in force" if v.is_current else f"in force until {v.valid_to}"
            return AsOf(
                status="in_force",
                message=f"{act_code} s. {section_id} as of {on}: version from {v.valid_from}, {when}",
                version=v,
                **base,
            )
    ended = max((v.valid_to for v in versions if v.valid_to and v.valid_to <= on), default=None)
    return AsOf(
        status="not_in_force",
        message=f"{act_code} s. {section_id} had no text in force on {on} (ended {ended})",
        **base,
    )
