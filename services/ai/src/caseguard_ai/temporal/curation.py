"""Parse and validate one curation file: the amendment history of sections of one act.

Pure: no database. ``parse`` turns the YAML into an ``Act`` or raises ``CurationError`` listing
every problem found, so a curator fixes a file in one pass. The format is documented in
``docs/engineering/temporal-curation.md``; in short::

    act: FWA                                   # the act code the sections belong to
    title: Fictional Widgets Act 2001 (TEST FIXTURE)
    source_url: https://example.invalid/fwa    # where the principal act is published
    curated_by: A. Curator
    verification_status: needs_review          # default for every record below
    last_verified_on: 2026-11-29
    sections:
      "3":                                     # the corpus.chunks.section_id scheme
        heading: Licence to sell widgets
        versions:                              # oldest first
          - valid_from: 2001-07-01
            text: ...
          - valid_from: 2005-01-01
            introduced_by: fwa-2005-s3         # the event that made this version
            text: ...
    events:
      - id: fwa-2005-s3                        # stable, unique in the file
        section: "3"
        change: substitute                     # amend | substitute | insert | omit | repeal
        amending_act: Fictional Widgets (Amendment) Act 2005 (TEST FIXTURE)
        commencement: 2005-01-01               # omit only with needs_confirmation: true
        source_url: https://example.invalid/fwa-2005

A version's period is half-open, ``[valid_from, valid_to)``. ``valid_to`` defaults to the next
version's ``valid_from``; the last version is open (current) unless it has an explicit
``valid_to``, which is only allowed when a ``repeal`` or ``omit`` event of the section commences
on that day. So each section has exactly one current version, or none once repealed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

import yaml

from caseguard_ai.db.tables import CHANGE_TYPES, EXTRACTION_METHODS, STATUSES

ENDING_CHANGES = ("repeal", "omit")  # the changes that can leave a section with no text in force

_ACT_KEYS = {
    "act",
    "title",
    "source_url",
    "curated_by",
    "verification_status",
    "last_verified_on",
    "notes",
    "sections",
    "events",
}
_SECTION_KEYS = {"heading", "versions"}
_VERSION_KEYS = {
    "valid_from",
    "valid_to",
    "text",
    "heading",
    "introduced_by",
    "source_url",
    "verification_status",
    "last_verified_on",
    "notes",
}
_EVENT_KEYS = {
    "id",
    "section",
    "change",
    "amending_act",
    "commencement",
    "source_url",
    "needs_confirmation",
    "human_confirmed",
    "extraction_method",
    "verification_status",
    "last_verified_on",
    "notes",
}
_SECTION_ID = re.compile(r"^(?:\d{1,4}[A-Z]{0,3}|O\.[IVXLC]+\.r\.\d{1,3}[A-Z]{0,2})$")
_EVENT_ID = re.compile(r"^[a-z0-9][a-z0-9._-]*$")


class CurationError(ValueError):
    """A curation file that cannot be loaded. ``problems`` lists every reason."""

    def __init__(self, source: str, problems: list[str]) -> None:
        self.source = source
        self.problems = problems
        super().__init__(f"{source}: " + "; ".join(problems))


@dataclass(frozen=True)
class Version:
    section_id: str
    heading: str | None
    text: str
    valid_from: date
    valid_to: date | None
    introduced_by: str | None
    source_url: str
    verification_status: str
    last_verified_on: date | None
    notes: str | None = None

    @property
    def is_current(self) -> bool:
        return self.valid_to is None


@dataclass(frozen=True)
class Event:
    key: str
    section_id: str
    change_type: str
    amending_act_title: str
    commencement_date: date | None
    source_url: str
    needs_confirmation: bool
    human_confirmed: bool
    extraction_method: str
    verification_status: str
    last_verified_on: date | None
    notes: str | None = None


@dataclass(frozen=True)
class Act:
    code: str
    title: str
    source_url: str
    source: str  # the file it came from, for provenance
    curated_by: str | None
    sections: dict[str, list[Version]] = field(default_factory=dict)  # oldest first
    events: list[Event] = field(default_factory=list)


def _str(value: Any) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _unknown(where: str, data: dict[str, Any], allowed: set[str], problems: list[str]) -> None:
    for key in sorted(set(data) - allowed):
        problems.append(f"{where}: unknown key {key!r}")


def _date(where: str, value: Any, problems: list[str], *, required: bool) -> date | None:
    if value is None:
        if required:
            problems.append(f"{where}: required")
        return None
    # YAML reads "2005-01-01 10:00" as a datetime, a subclass of date: refuse it, a period is
    # whole days (and mixing the two breaks sorting).
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    problems.append(f"{where}: {value!r} is not a YYYY-MM-DD date")
    return None


def _status(where: str, value: Any, default: str, problems: list[str]) -> str:
    status = value if value is not None else default
    if status not in STATUSES:
        problems.append(f"{where}: verification_status {status!r} is not one of {STATUSES}")
    return str(status)


def _check_verified(where: str, status: str, on: date | None, problems: list[str]) -> None:
    if status == "verified" and on is None:
        problems.append(f"{where}: a verified record needs last_verified_on")


def _bool(where: str, value: Any, problems: list[str]) -> bool:
    if value is None:
        return False
    if isinstance(value, bool):
        return value
    problems.append(f"{where}: {value!r} is not true or false")
    return False


def _section_id(value: Any) -> str | None:
    # YAML reads an unquoted 497 as an int; accept it, the id is still "497".
    sid = str(value).strip() if isinstance(value, str | int) else None
    return sid if sid and _SECTION_ID.match(sid) else None


def _events(raw: Any, defaults: dict[str, Any], problems: list[str]) -> list[Event]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        problems.append("events: must be a list")
        return []
    events: list[Event] = []
    seen: set[str] = set()
    for i, item in enumerate(raw):
        where = f"events[{i}]"
        if not isinstance(item, dict):
            problems.append(f"{where}: must be a mapping")
            continue
        _unknown(where, item, _EVENT_KEYS, problems)
        key = _str(item.get("id"))
        if key is None or not _EVENT_ID.match(key):
            problems.append(f"{where}: id must be lower-case letters, digits, '.', '_' or '-'")
            continue
        where = f"event {key}"
        if key in seen:
            problems.append(f"{where}: duplicate id")
        seen.add(key)
        sid = _section_id(item.get("section"))
        if sid is None:
            problems.append(f"{where}: section {item.get('section')!r} is not a section id")
        change = item.get("change")
        if change not in CHANGE_TYPES:
            problems.append(f"{where}: change {change!r} is not one of {CHANGE_TYPES}")
        amending = _str(item.get("amending_act"))
        if amending is None:
            problems.append(f"{where}: amending_act is required")
        url = _str(item.get("source_url"))
        if url is None:
            problems.append(f"{where}: source_url is required (NFR-1 provenance)")
        commencement = _date(
            f"{where} commencement", item.get("commencement"), problems, required=False
        )
        needs = _bool(f"{where} needs_confirmation", item.get("needs_confirmation"), problems)
        if commencement is None and not needs:
            problems.append(f"{where}: no commencement date, so needs_confirmation must be true")
        confirmed = _bool(f"{where} human_confirmed", item.get("human_confirmed"), problems)
        if needs and confirmed:
            problems.append(f"{where}: cannot both need confirmation and be human_confirmed")
        method = item.get("extraction_method", "human")
        if method not in EXTRACTION_METHODS:
            problems.append(
                f"{where}: extraction_method {method!r} is not one of {EXTRACTION_METHODS}"
            )
        status = _status(where, item.get("verification_status"), defaults["status"], problems)
        verified_on = (
            _date(
                f"{where} last_verified_on", item.get("last_verified_on"), problems, required=False
            )
            or defaults["verified_on"]
        )
        _check_verified(where, status, verified_on, problems)
        events.append(
            Event(
                key=key,
                section_id=sid or "",
                change_type=str(change),
                amending_act_title=amending or "",
                commencement_date=commencement,
                source_url=url or "",
                needs_confirmation=needs,
                human_confirmed=confirmed,
                extraction_method=str(method),
                verification_status=status,
                last_verified_on=verified_on,
                notes=_str(item.get("notes")),
            )
        )
    return events


def _versions(
    sid: str,
    raw: Any,
    defaults: dict[str, Any],
    events: dict[str, Event],
    problems: list[str],
) -> list[Version]:
    where = f"section {sid}"
    if raw is None:
        return []  # declared for its events only: not curated
    if not isinstance(raw, dict):
        problems.append(f"{where}: must be a mapping")
        return []
    _unknown(where, raw, _SECTION_KEYS, problems)
    items = raw.get("versions") or []
    if not isinstance(items, list):
        problems.append(f"{where}: versions must be a list")
        return []
    parsed: list[dict[str, Any]] = []
    for i, item in enumerate(items):
        vwhere = f"{where} versions[{i}]"
        if not isinstance(item, dict):
            problems.append(f"{vwhere}: must be a mapping")
            continue
        _unknown(vwhere, item, _VERSION_KEYS, problems)
        start = _date(f"{vwhere} valid_from", item.get("valid_from"), problems, required=True)
        end = _date(f"{vwhere} valid_to", item.get("valid_to"), problems, required=False)
        text = item.get("text")
        if not isinstance(text, str) or not text.strip():
            problems.append(f"{vwhere}: text is required (the full text of this version)")
        if start is None:
            continue
        parsed.append({"i": i, "where": vwhere, "start": start, "end": end, "item": item})

    starts = [p["start"] for p in parsed]
    if starts != sorted(starts) or len(set(starts)) != len(starts):
        problems.append(f"{where}: versions must be listed oldest first, with distinct valid_from")
        return []

    ending = {
        e.commencement_date
        for e in events.values()
        if e.section_id == sid and e.change_type in ENDING_CHANGES and e.commencement_date
    }
    versions: list[Version] = []
    for n, p in enumerate(parsed):
        vwhere, item, start, end = p["where"], p["item"], p["start"], p["end"]
        nxt = parsed[n + 1]["start"] if n + 1 < len(parsed) else None
        if end is None:
            end = nxt
        elif end <= start:
            problems.append(f"{vwhere}: valid_to {end} is not after valid_from {start}")
        elif nxt is not None and end > nxt:
            problems.append(f"{vwhere}: valid_to {end} overlaps the next version from {nxt}")
        if end is not None and (nxt is None or end < nxt) and end not in ending:
            # A gap, or a closed last version: only a repeal or omission can end a section.
            problems.append(
                f"{vwhere}: ends on {end} with no version after it; that needs a repeal or "
                "omit event of this section commencing that day"
            )
        introduced = _str(item.get("introduced_by"))
        if introduced is not None:
            event = events.get(introduced)
            if event is None:
                problems.append(f"{vwhere}: introduced_by {introduced!r} is no event in this file")
            elif event.section_id != sid:
                problems.append(
                    f"{vwhere}: introduced_by {introduced!r} changed section "
                    f"{event.section_id}, not {sid}"
                )
            elif event.commencement_date is not None and event.commencement_date != start:
                problems.append(
                    f"{vwhere}: valid_from {start} differs from the commencement "
                    f"{event.commencement_date} of {introduced}"
                )
        status = _status(vwhere, item.get("verification_status"), defaults["status"], problems)
        verified_on = (
            _date(
                f"{vwhere} last_verified_on", item.get("last_verified_on"), problems, required=False
            )
            or defaults["verified_on"]
        )
        _check_verified(vwhere, status, verified_on, problems)
        versions.append(
            Version(
                section_id=sid,
                heading=_str(item.get("heading")) or _str(raw.get("heading")),
                text=str(item.get("text") or "").strip(),
                valid_from=start,
                valid_to=end,
                introduced_by=introduced,
                source_url=_str(item.get("source_url")) or defaults["source_url"],
                verification_status=status,
                last_verified_on=verified_on,
                notes=_str(item.get("notes")),
            )
        )
    # Only the last version can be open, so there is at most one current version by construction.
    return versions


def _boundary_problems(event: Event, versions: list[Version]) -> list[str]:
    """A dated event on a curated section must be where its versions change.

    Otherwise ``as_of`` would serve text the event already changed or repealed as current. An
    amend, substitute or insert commences on some version's ``valid_from``; a repeal or omit on
    a ``valid_to`` that no version continues from (the closed last version, or a gap). Events
    before the earliest recorded version are outside coverage and allowed; so is an event still
    flagged ``needs_confirmation``.
    """
    on = event.commencement_date
    if not versions or on is None or event.needs_confirmation or on < versions[0].valid_from:
        return []
    starts = {v.valid_from for v in versions}
    if event.change_type in ENDING_CHANGES:
        ends = {v.valid_to for v in versions if v.valid_to is not None} - starts
        if on not in ends:
            return [
                f"event {event.key}: {event.change_type} on {on}, but no version of section "
                f"{event.section_id} ends that day (close the last version with valid_to: {on})"
            ]
    elif on not in starts:
        return [
            f"event {event.key}: {event.change_type} on {on}, but no version of section "
            f"{event.section_id} starts that day (add the version it made)"
        ]
    return []


def parse(data: Any, source: str) -> Act:
    """Validate one curation document. Raises ``CurationError`` with every problem."""
    problems: list[str] = []
    if not isinstance(data, dict):
        raise CurationError(source, ["the file must be a mapping"])
    _unknown("file", data, _ACT_KEYS, problems)
    code = _str(data.get("act"))
    title = _str(data.get("title"))
    url = _str(data.get("source_url"))
    for name, value in (("act", code), ("title", title), ("source_url", url)):
        if value is None:
            problems.append(f"file: {name} is required")
    status = data.get("verification_status") or "unverified"
    if status not in STATUSES:
        problems.append(f"file: verification_status {status!r} is not one of {STATUSES}")
    defaults = {
        "status": status if status in STATUSES else "unverified",
        "verified_on": _date(
            "file last_verified_on", data.get("last_verified_on"), problems, required=False
        ),
        "source_url": url or "",
    }
    events = _events(data.get("events"), defaults, problems)
    by_key = {e.key: e for e in events}

    raw_sections = data.get("sections") or {}
    if not isinstance(raw_sections, dict):
        problems.append("file: sections must be a mapping of section id to section")
        raw_sections = {}
    sections: dict[str, list[Version]] = {}
    for raw_id, raw in raw_sections.items():
        sid = _section_id(raw_id)
        if sid is None:
            problems.append(f"sections: {raw_id!r} is not a section id (e.g. 497, 24A, O.XXI.r.60)")
            continue
        if sid in sections:
            problems.append(f"sections: {sid} is listed twice")
        sections[sid] = _versions(sid, raw, defaults, by_key, problems)
    for event in events:
        if event.section_id and event.section_id not in sections:
            problems.append(f"event {event.key}: section {event.section_id} is not under sections")
        else:
            problems.extend(_boundary_problems(event, sections.get(event.section_id) or []))
    if problems:
        raise CurationError(source, problems)
    return Act(
        code=code or "",
        title=title or "",
        source_url=url or "",
        source=source,
        curated_by=_str(data.get("curated_by")),
        sections=sections,
        events=events,
    )


def read(path: Path) -> Act:
    """Read and validate one curation file."""
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except UnicodeDecodeError as exc:
        raise CurationError(path.name, [f"not UTF-8 text: {exc}"]) from exc
    except yaml.YAMLError as exc:
        raise CurationError(path.name, [f"not valid YAML: {exc}"]) from exc
    return parse(data, path.name)
