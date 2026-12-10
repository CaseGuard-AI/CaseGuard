"""Build the knowledge graph from the corpus (#210, FR-GRAPH-1, PRD §9, ADR-0011).

    pnpm ai:graph-build

One pass over the judgments in ``corpus.documents``:

- ``CITES_JUDGMENT`` from ``raw.cited_cases`` (metadata) and law-report citations matched in
  ``full_text`` (regex), resolved against ``corpus.documents.citation`` and
  ``raw.all_citations``. An unresolved citation becomes a judgment entity without a ref,
  labelled by the citation.
- ``CITES_SECTION`` from section references in ``raw.cited_laws`` (metadata) and ``full_text``
  (regex). A section entity points at its statute's document when the code resolves to one.
- ``CONNECTED_CASE`` from ``raw.connected_cases`` (metadata), resolved by citation or by case
  number (the same court preferred).
- ``OVERRULES`` only from an explicit ``raw.overrules`` list (§9.2). The collector does not emit
  that key yet; nothing is ever inferred.
- ``AMENDS``, ``SUBSTITUTES``, ``INSERTS``, ``OMITS`` and ``REPEALS`` (FR-GRAPH-2) from
  ``corpus.amendment_events`` (#275, loaded by ``pnpm temporal:load``): amending act → section,
  dated by the commencement, with the event's method, confirmation and verification status. The
  section entity is the one ``CITES_SECTION`` uses ("s.497 CrPC"), so citations and amendments
  meet on one node.

Every edge carries its provenance: the judgment it came from, the extraction method and a
confidence. Metadata beats regex for the same relation.

**Idempotent.** New edges are staged, upserted on the identity key, and machine edges the run
no longer produced are deleted; human-entered or human-confirmed edges are never touched. A
re-run over an unchanged corpus changes nothing. Amendment edges mirror
``corpus.amendment_events`` exactly: the events table is their source of truth (human
confirmation lives on the event), so an edge whose event is gone is removed.
"""

from __future__ import annotations

import argparse
import sys
import uuid
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from sqlalchemy import Connection, Engine, create_engine, text

from caseguard_ai.config import DatabaseSettings
from caseguard_ai.graph.citations import (
    CODES,
    Code,
    canonical_section_number,
    find_citations,
    find_sections,
    normalise_case_number,
    normalise_citation,
    normalise_court,
)

METADATA = "metadata"
REGEX = "regex"
CONFIDENCE = {METADATA: 0.9, REGEX: 0.7}
OVERRULES_CONFIDENCE = 1.0  # an explicit statement in the source metadata

EntityKey = tuple[str, str]  # (type, key)


@dataclass(frozen=True)
class Entity:
    type: str
    key: str
    label: str
    ref_id: uuid.UUID | None = None


@dataclass(frozen=True)
class Edge:
    type: str
    src: EntityKey
    dst: EntityKey
    provenance_doc_id: uuid.UUID
    extraction_method: str
    confidence: float
    valid_from: date | None


@dataclass
class Report:
    judgments: int = 0
    entities: int = 0
    edges: int = 0
    inserted: int = 0
    updated: int = 0
    removed: int = 0
    by_type: dict[str, int] = field(default_factory=dict)

    def line(self) -> str:
        types = ", ".join(f"{k} {v}" for k, v in sorted(self.by_type.items())) or "none"
        return (
            f"graph: {self.judgments} judgments, {self.entities} entities, {self.edges} edges "
            f"({types}); {self.inserted} added, {self.updated} updated, {self.removed} removed"
        )


# ── resolution ─────────────────────────────────────────────────────────────────────────────


def doc_key(doc_id: uuid.UUID) -> str:
    return f"doc:{doc_id}"


@dataclass
class Resolver:
    """Maps citation strings and case numbers to corpus judgments, and codes to statutes."""

    by_citation: dict[str, uuid.UUID | None] = field(default_factory=dict)  # None: ambiguous
    by_case_number: dict[str, list[tuple[uuid.UUID, str | None]]] = field(
        default_factory=lambda: defaultdict(list)
    )
    statutes: dict[str, uuid.UUID] = field(default_factory=dict)  # code abbreviation → doc

    def add_citation(self, value: str, doc_id: uuid.UUID) -> None:
        norm = normalise_citation(value)
        seen = self.by_citation.get(norm, doc_id)
        self.by_citation[norm] = doc_id if seen == doc_id else None

    def citation(self, value: str) -> uuid.UUID | None:
        return self.by_citation.get(normalise_citation(value))

    def case_number(self, value: str, court: str | None) -> uuid.UUID | None:
        candidates = self.by_case_number.get(normalise_case_number(value), [])
        if len(candidates) > 1:
            candidates = [c for c in candidates if court and c[1] == court]
        return candidates[0][0] if len(candidates) == 1 else None


_INDEX = text(
    """
    SELECT id, citation, case_number, court, raw -> 'all_citations' AS all_citations
      FROM corpus.documents WHERE kind = 'judgment'
    """
)

# Every code in one query. The shortest matching title is the code itself, not an amending act.
_STATUTES = text(
    """
    SELECT DISTINCT ON (c.abbr) c.abbr, d.id
      FROM unnest(CAST(:abbrs AS text[]), CAST(:patterns AS text[])) AS c(abbr, pattern)
      JOIN corpus.documents d ON d.kind = 'statute' AND d.title ILIKE c.pattern
     ORDER BY c.abbr, length(d.title), d.id
    """
)


def statute_ids(conn: Connection, codes: Iterable[Code] = CODES) -> dict[str, uuid.UUID]:
    """Each code's principal statute document (code abbreviation → document id), for the codes
    the corpus holds. Shared with ``temporal.lookup``, which maps the other way."""
    codes = list(codes)
    if not codes:
        return {}
    rows = conn.execute(
        _STATUTES,
        {
            "abbrs": [c.abbreviation for c in codes],
            "patterns": [c.title_pattern for c in codes],
        },
    )
    return {r.abbr: r.id for r in rows}


def build_resolver(conn: Connection, codes: Iterable[Code] = CODES) -> Resolver:
    resolver = Resolver()
    for r in conn.execute(_INDEX):
        if r.citation:
            resolver.add_citation(r.citation, r.id)
        for value in r.all_citations if isinstance(r.all_citations, list) else []:
            if isinstance(value, str) and value.strip():
                resolver.add_citation(value, r.id)
        if r.case_number:
            resolver.by_case_number[normalise_case_number(r.case_number)].append((r.id, r.court))
    resolver.statutes = statute_ids(conn, codes)
    return resolver


# ── extraction ─────────────────────────────────────────────────────────────────────────────


def _strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value] if value.strip() else []
    if isinstance(value, list):
        return [v.strip() for v in value if isinstance(v, str) and v.strip()]
    return []


def _judgment_entity(resolver: Resolver, value: str, resolved: uuid.UUID | None) -> Entity:
    if resolved is not None:
        return Entity("judgment", doc_key(resolved), value, resolved)
    norm = normalise_citation(value)
    return Entity("judgment", f"cite:{norm}", " ".join(value.split()))


def extract(
    row: Any, resolver: Resolver
) -> tuple[Entity, list[Entity], dict[tuple[str, EntityKey], tuple[str, float]]]:
    """One judgment's own entity, the entities it points at, and its relations
    ``(type, target) → (method, confidence)``, metadata preferred over regex."""
    me = Entity("judgment", doc_key(row.id), row.citation or row.title, row.id)
    raw: dict[str, Any] = row.raw if isinstance(row.raw, dict) else {}
    targets: list[Entity] = []
    relations: dict[tuple[str, EntityKey], tuple[str, float]] = {}

    def relate(edge_type: str, target: Entity, method: str, confidence: float) -> None:
        if (target.type, target.key) == (me.type, me.key):
            return  # a judgment's own citation in its header
        rel = (edge_type, (target.type, target.key))
        if rel in relations and relations[rel][1] >= confidence:
            return
        targets.append(target)
        relations[rel] = (method, confidence)

    def judgment(value: str) -> Entity:
        return _judgment_entity(resolver, value, resolver.citation(value))

    for value in _strings(raw.get("cited_cases")):
        relate("CITES_JUDGMENT", judgment(value), METADATA, CONFIDENCE[METADATA])
    for value in find_citations(row.full_text):
        relate("CITES_JUDGMENT", judgment(value), REGEX, CONFIDENCE[REGEX])

    def section_entity(label: str, code: Code) -> Entity:
        return Entity("section", label, label, resolver.statutes.get(code.abbreviation))

    for value in _strings(raw.get("cited_laws")):
        for ref in find_sections(value):
            relate(
                "CITES_SECTION", section_entity(ref.label, ref.code), METADATA, CONFIDENCE[METADATA]
            )
    for ref in find_sections(row.full_text):
        relate("CITES_SECTION", section_entity(ref.label, ref.code), REGEX, CONFIDENCE[REGEX])

    for value in _strings(raw.get("connected_cases")):
        resolved = resolver.citation(value) or resolver.case_number(value, row.court)
        if resolved is not None:
            target = Entity("judgment", doc_key(resolved), value, resolved)
        elif find_citations(value):
            target = _judgment_entity(resolver, value, None)
        else:
            target = Entity("judgment", f"case:{normalise_case_number(value)}", value)
        relate("CONNECTED_CASE", target, METADATA, CONFIDENCE[METADATA])

    for value in _strings(raw.get("overrules")):
        relate("OVERRULES", judgment(value), METADATA, OVERRULES_CONFIDENCE)

    return me, targets, relations


# ── writing ────────────────────────────────────────────────────────────────────────────────

_JUDGMENTS = text(
    """
    SELECT id, title, citation, court, decided_on, raw, full_text
      FROM corpus.documents WHERE kind = 'judgment' ORDER BY id
    """
)

_UPSERT_ENTITY = text(
    """
    INSERT INTO corpus.graph_entities (type, ref_table, ref_id, label, key)
    VALUES (:type, :ref_table, :ref_id, :label, :key)
    ON CONFLICT (type, key) DO UPDATE
       SET ref_table = EXCLUDED.ref_table, ref_id = EXCLUDED.ref_id, label = EXCLUDED.label
     WHERE (graph_entities.ref_table, graph_entities.ref_id, graph_entities.label)
           IS DISTINCT FROM (EXCLUDED.ref_table, EXCLUDED.ref_id, EXCLUDED.label)
    """
)

_STAGE = text(
    """
    CREATE TEMPORARY TABLE graph_build_edges (
        type text, src_type text, src_key text, dst_type text, dst_key text,
        provenance_doc_id uuid, extraction_method text, confidence double precision,
        valid_from date
    ) ON COMMIT DROP
    """
)

_STAGE_ROW = text(
    """
    INSERT INTO graph_build_edges VALUES (:type, :src_type, :src_key, :dst_type, :dst_key,
        :provenance_doc_id, :extraction_method, :confidence, :valid_from)
    """
)

_RESOLVED = """
    SELECT b.type, s.id AS src, d.id AS dst, b.provenance_doc_id, b.extraction_method,
           b.confidence, b.valid_from
      FROM graph_build_edges b
      JOIN corpus.graph_entities s ON (s.type, s.key) = (b.src_type, b.src_key)
      JOIN corpus.graph_entities d ON (d.type, d.key) = (b.dst_type, b.dst_key)
"""

# A human-confirmed edge keeps what the human saw; only machine edges are refreshed.
_UPSERT_EDGES = text(
    f"""
    WITH upserted AS (
        INSERT INTO corpus.graph_edges (type, src_entity, dst_entity, provenance_doc_id,
                                        extraction_method, confidence, valid_from)
        {_RESOLVED}
        ON CONFLICT ON CONSTRAINT graph_edges_identity_key DO UPDATE
           SET extraction_method = EXCLUDED.extraction_method,
               confidence = EXCLUDED.confidence,
               valid_from = EXCLUDED.valid_from
         WHERE NOT graph_edges.human_confirmed
           AND graph_edges.extraction_method <> 'human'
           AND (graph_edges.extraction_method, graph_edges.confidence, graph_edges.valid_from)
               IS DISTINCT FROM (EXCLUDED.extraction_method, EXCLUDED.confidence,
                                 EXCLUDED.valid_from)
        RETURNING (xmax = 0) AS inserted
    )
    SELECT count(*) FILTER (WHERE inserted) AS inserted,
           count(*) FILTER (WHERE NOT inserted) AS updated
      FROM upserted
    """  # noqa: S608 - a fixed fragment, no input
)

_REMOVE_STALE = text(
    f"""
    DELETE FROM corpus.graph_edges g
     WHERE g.extraction_method IN ('metadata', 'regex') AND NOT g.human_confirmed
       AND NOT (g.type = ANY(:amendment_types))
       AND NOT EXISTS (
           SELECT 1 FROM ({_RESOLVED}) n
            WHERE (n.type, n.src, n.dst, n.provenance_doc_id)
                  = (g.type, g.src_entity, g.dst_entity, g.provenance_doc_id))
    """  # noqa: S608 - a fixed fragment, no input
)

# Unresolved names nobody points at any more, and judgments/statutes that left the corpus.
# Canonical ``statute`` and ``court`` entities populated from corpus.documents are kept.
_REMOVE_ORPHANS = text(
    """
    DELETE FROM corpus.graph_entities e
     WHERE (e.type NOT IN ('statute', 'court')
            AND e.key NOT LIKE 'doc:%'
            AND NOT EXISTS (SELECT 1 FROM corpus.graph_edges g
                             WHERE g.src_entity = e.id OR g.dst_entity = e.id))
        OR (e.key LIKE 'doc:%'
            AND NOT EXISTS (SELECT 1 FROM corpus.documents d WHERE d.id = e.ref_id))
        OR (e.type = 'statute' AND e.ref_id IS NOT NULL
            AND NOT EXISTS (SELECT 1 FROM corpus.documents d WHERE d.id = e.ref_id))
    """
)


def _entity_params(entities: Iterable[Entity]) -> list[dict[str, Any]]:
    return [
        {
            "type": e.type,
            "key": e.key,
            "label": e.label,
            "ref_id": e.ref_id,
            "ref_table": "documents" if e.ref_id else None,
        }
        for e in entities
    ]


# ── amendment edges (FR-GRAPH-2, #275) ─────────────────────────────────────────────────────

AMENDMENT_EDGES = {
    "amend": "AMENDS",
    "substitute": "SUBSTITUTES",
    "insert": "INSERTS",
    "omit": "OMITS",
    "repeal": "REPEALS",
}
HUMAN_CONFIRMED_CONFIDENCE = 1.0
NEEDS_CONFIRMATION_CONFIDENCE = 0.5  # flagged for a human (§10.1)


def section_label(act_code: str, section_id: str) -> str:
    """The section entity key the citation pass uses: "s.489F PPC", "Art.199 Constitution".
    Uses ``canonical_section_number`` so hyphens ("489-F" vs "489F") never split one section
    across two nodes."""
    norm = canonical_section_number(section_id)
    if act_code == "Constitution":
        return f"Art.{norm} {act_code}"
    if norm.startswith("O."):  # a CPC First Schedule rule, "O.XXI.r.60"
        return f"{norm} {act_code}"
    return f"s.{norm} {act_code}"


def _act_entity(title: str, doc_id: uuid.UUID | None) -> Entity:
    if doc_id is not None:
        return Entity("amendment_act", doc_key(doc_id), title, doc_id)
    return Entity("amendment_act", "act:" + " ".join(title.lower().split()), title)


def _confidence(event: Any) -> float:
    if event.human_confirmed:
        return HUMAN_CONFIRMED_CONFIDENCE
    if event.needs_confirmation:
        return NEEDS_CONFIRMATION_CONFIDENCE
    return CONFIDENCE[REGEX] if event.extraction_method == REGEX else CONFIDENCE[METADATA]


@dataclass
class AmendmentCounts:
    inserted: int = 0
    updated: int = 0
    removed: int = 0


# amending_document_id has no foreign key (a dump restore truncates the documents), so it can
# be stale. graph_edges.provenance_doc_id does have one: a stale id becomes NULL here, or it
# would roll back the whole build. The next temporal:load resolves it again.
_EVENTS = text(
    """
    SELECT e.act_code, e.section_id, e.change_type, e.amending_act_title,
           d.id AS amending_document_id, e.commencement_date, e.extraction_method,
           e.needs_confirmation, e.human_confirmed, e.verification_status
      FROM corpus.amendment_events e
      LEFT JOIN corpus.documents d ON d.id = e.amending_document_id
     ORDER BY e.act_code, e.event_key
    """
)

# Dropped first so a second sync in the same transaction starts clean.
_DROP_AMENDMENTS = text("DROP TABLE IF EXISTS graph_build_amendments")

_STAGE_AMENDMENTS = text(
    """
    CREATE TEMPORARY TABLE graph_build_amendments (
        type text, src_type text, src_key text, dst_type text, dst_key text,
        provenance_doc_id uuid, extraction_method text, confidence double precision,
        valid_from date, human_confirmed boolean, verification_status text
    ) ON COMMIT DROP
    """
)

_STAGE_AMENDMENT = text(
    """
    INSERT INTO graph_build_amendments VALUES (:type, :src_type, :src_key, :dst_type, :dst_key,
        :provenance_doc_id, :extraction_method, :confidence, :valid_from, :human_confirmed,
        :verification_status)
    """
)

_AMENDMENTS = """
    SELECT b.type, s.id AS src, d.id AS dst, b.provenance_doc_id, b.extraction_method,
           b.confidence, b.valid_from, b.human_confirmed, b.verification_status
      FROM graph_build_amendments b
      JOIN corpus.graph_entities s ON (s.type, s.key) = (b.src_type, b.src_key)
      JOIN corpus.graph_entities d ON (d.type, d.key) = (b.dst_type, b.dst_key)
"""

# provenance_doc_id is NULL while the amending act is not in the corpus, and NULLs never
# conflict on the identity key, so these match with IS NOT DISTINCT FROM instead of ON CONFLICT.
_SAME = """
    n.type = g.type AND n.src = g.src_entity AND n.dst = g.dst_entity
    AND n.provenance_doc_id IS NOT DISTINCT FROM g.provenance_doc_id
"""

_REMOVE_AMENDMENTS = text(
    f"""
    DELETE FROM corpus.graph_edges g
     WHERE g.type = ANY(:types)
       AND NOT EXISTS (SELECT 1 FROM ({_AMENDMENTS}) n WHERE {_SAME})
    """  # noqa: S608 - fixed fragments, no input
)

_UPDATE_AMENDMENTS = text(
    f"""
    UPDATE corpus.graph_edges g
       SET extraction_method = n.extraction_method, confidence = n.confidence,
           valid_from = n.valid_from, human_confirmed = n.human_confirmed,
           verification_status = n.verification_status
      FROM ({_AMENDMENTS}) n
     WHERE {_SAME}
       AND (g.extraction_method, g.confidence, g.valid_from, g.human_confirmed,
            g.verification_status)
           IS DISTINCT FROM (n.extraction_method, n.confidence, n.valid_from,
                             n.human_confirmed, n.verification_status)
    """  # noqa: S608 - fixed fragments, no input
)

_INSERT_AMENDMENTS = text(
    f"""
    INSERT INTO corpus.graph_edges (type, src_entity, dst_entity, provenance_doc_id,
                                    extraction_method, confidence, valid_from, human_confirmed,
                                    verification_status)
    SELECT n.type, n.src, n.dst, n.provenance_doc_id, n.extraction_method, n.confidence,
           n.valid_from, n.human_confirmed, n.verification_status
      FROM ({_AMENDMENTS}) n
     WHERE NOT EXISTS (SELECT 1 FROM corpus.graph_edges g WHERE {_SAME})
    """  # noqa: S608 - fixed fragments, no input
)


def sync_amendment_edges(conn: Connection, resolver: Resolver) -> AmendmentCounts:
    """Make the amendment edges match ``corpus.amendment_events`` (FR-GRAPH-2)."""
    entities: dict[EntityKey, Entity] = {}
    staged: dict[tuple[str, EntityKey, EntityKey, uuid.UUID | None], dict[str, Any]] = {}
    for event in conn.execute(_EVENTS):
        act = _act_entity(event.amending_act_title, event.amending_document_id)
        label = section_label(event.act_code, event.section_id)
        section = Entity("section", label, label, resolver.statutes.get(event.act_code))
        src, dst = (act.type, act.key), (section.type, section.key)
        entities.setdefault(src, act)
        entities.setdefault(dst, section)
        edge_type = AMENDMENT_EDGES[event.change_type]
        # One edge per act, section and change: two events that collapse keep the first.
        staged.setdefault(
            (edge_type, src, dst, event.amending_document_id),
            {
                "type": edge_type,
                "src_type": src[0],
                "src_key": src[1],
                "dst_type": dst[0],
                "dst_key": dst[1],
                "provenance_doc_id": event.amending_document_id,
                "extraction_method": event.extraction_method,
                "confidence": _confidence(event),
                "valid_from": event.commencement_date,
                "human_confirmed": event.human_confirmed,
                "verification_status": event.verification_status,
            },
        )
    if entities:
        conn.execute(_UPSERT_ENTITY, _entity_params(entities.values()))
    conn.execute(_DROP_AMENDMENTS)
    conn.execute(_STAGE_AMENDMENTS)
    if staged:
        conn.execute(_STAGE_AMENDMENT, list(staged.values()))
    counts = AmendmentCounts()
    counts.removed = conn.execute(
        _REMOVE_AMENDMENTS, {"types": list(AMENDMENT_EDGES.values())}
    ).rowcount
    counts.updated = conn.execute(_UPDATE_AMENDMENTS).rowcount
    counts.inserted = conn.execute(_INSERT_AMENDMENTS).rowcount
    return counts


def build(engine: Engine) -> Report:
    """Build or refresh the whole graph in one transaction."""
    report = Report()
    with engine.begin() as conn:
        resolver = build_resolver(conn)
        entities: dict[EntityKey, Entity] = {}
        edges: list[Edge] = []
        seen_connected_pairs: set[frozenset[EntityKey]] = set()

        # Emit canonical P0 ``statute`` entities for every matched legislation document.
        for abbr, sid in resolver.statutes.items():
            title_row = conn.execute(
                text("SELECT title FROM corpus.documents WHERE id = :id"), {"id": sid}
            ).first()
            label = title_row.title if title_row else abbr
            entities[("statute", f"statute:{abbr}")] = Entity(
                "statute", f"statute:{abbr}", label, sid
            )

        for row in conn.execute(_JUDGMENTS, execution_options={"yield_per": 200}):
            report.judgments += 1
            court_norm = normalise_court(row.court)
            if court_norm is not None:
                c_key, c_label = court_norm
                entities.setdefault(("court", c_key), Entity("court", c_key, c_label, None))
            me, targets, relations = extract(row, resolver)
            entities[(me.type, me.key)] = me
            for target in targets:
                # A resolved judgment's own entity wins over the label another judgment used.
                entities.setdefault((target.type, target.key), target)
            for (edge_type, dst), (method, confidence) in relations.items():
                src_ek = (me.type, me.key)
                if edge_type == "CONNECTED_CASE":
                    # Canonical undirected deduplication: one row per unordered pair so mutual
                    # references never create duplicate reverse CONNECTED_CASE rows.
                    pair = frozenset((src_ek, dst))
                    if pair in seen_connected_pairs:
                        continue
                    seen_connected_pairs.add(pair)
                edges.append(
                    Edge(
                        edge_type,
                        src_ek,
                        dst,
                        row.id,
                        method,
                        confidence,
                        row.decided_on,
                    )
                )
        # Resolved judgments are labelled by their own citation or title, not by how they
        # were cited.
        for r in conn.execute(
            text("SELECT id, title, citation FROM corpus.documents WHERE kind = 'judgment'")
        ):
            key = ("judgment", doc_key(r.id))
            if key in entities:
                entities[key] = Entity("judgment", key[1], r.citation or r.title, r.id)

        if entities:
            conn.execute(_UPSERT_ENTITY, _entity_params(entities.values()))
        conn.execute(_STAGE)
        if edges:
            conn.execute(
                _STAGE_ROW,
                [
                    {
                        "type": e.type,
                        "src_type": e.src[0],
                        "src_key": e.src[1],
                        "dst_type": e.dst[0],
                        "dst_key": e.dst[1],
                        "provenance_doc_id": e.provenance_doc_id,
                        "extraction_method": e.extraction_method,
                        "confidence": e.confidence,
                        "valid_from": e.valid_from,
                    }
                    for e in edges
                ],
            )
        counts = conn.execute(_UPSERT_EDGES).one()
        report.inserted, report.updated = int(counts.inserted), int(counts.updated)
        report.removed = conn.execute(
            _REMOVE_STALE, {"amendment_types": list(AMENDMENT_EDGES.values())}
        ).rowcount
        amended = sync_amendment_edges(conn, resolver)
        report.inserted += amended.inserted
        report.updated += amended.updated
        report.removed += amended.removed
        conn.execute(_REMOVE_ORPHANS)
        report.entities = conn.execute(
            text("SELECT count(*) FROM corpus.graph_entities")
        ).scalar_one()
        for t, n in conn.execute(
            text("SELECT type, count(*) FROM corpus.graph_edges GROUP BY type")
        ):
            report.by_type[t] = int(n)
        report.edges = sum(report.by_type.values())
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build the knowledge graph (corpus.graph_entities, corpus.graph_edges) "
        "from corpus.documents. Idempotent: safe to re-run after every load."
    )
    parser.parse_args([a for a in (sys.argv[1:] if argv is None else argv) if a != "--"])
    engine = create_engine(DatabaseSettings().sqlalchemy_url)
    try:
        report = build(engine)
    finally:
        engine.dispose()
    print(report.line())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
