"""GraphRAG expansion, legal-status safety & constraint checks (plan 0093, FR-RES-3, FR-TRUST-7).

Implements:
1. **Expansion (`expand_and_constrain`):** Walks verified/cited relationships from Stage-1 fused
   public corpus seeds (NEVER private ``ai.case_chunks``, FR-CASE-6) up to ``depth`` (1 default,
   2 supported for ablation), returning at most ``max_statute`` + ``max_judgment`` representative
   corpus passages annotated with full ``graph_provenance`` metadata, within a hard SQL timeout
   (default ``500 ms``) that falls back cleanly on timeout/error.
2. **Legal-Status Safety (`graph_legal_status`):**
   - Authoritative blocking legal status (``overruled``, ``repealed``) applies ONLY when:
     * edge is verified/confirmed: ``verification_status == 'verified'`` OR
       ``human_confirmed == True`` OR (``type == 'OVERRULES'`` AND ``extraction_method == 'metadata'``
       AND ``confidence == 1.0``), AND
     * temporal validity holds on ``as_of`` (date ``D`` or today): ``valid_from IS NOT NULL`` AND
       ``valid_from <= D`` AND (``valid_to IS NULL`` OR ``D < valid_to``).
   - ``unverified`` / ``needs_review`` edges NEVER demote candidates and NEVER emit blocking flags
     (returned strictly as ``informational`` metadata).
   - Routine amendments (``AMENDS``, ``SUBSTITUTES``, ``INSERTS``) NEVER auto-block or demote!
     Post-date changes (``valid_from > D``) emit non-blocking ``amended_since`` only.
   - Contradicting authoritative edges emit a non-overridable blocking ``conflict`` flag.
   - ``constraint_demotion`` defaults to ``0.0`` (flag-only); non-zero values are strictly an
     experimental hypothesis.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from sqlalchemy import Connection, text
from sqlalchemy.exc import SQLAlchemyError

from caseguard_ai.graph.build import doc_key, section_label, statute_ids
from caseguard_ai.graph.traverse import walk
from caseguard_ai.retrieval.hybrid import CORPUS, Key, Passage

EXPANSION_EDGE_TYPES: tuple[str, ...] = (
    "CITES_SECTION",
    "CITES_JUDGMENT",
    "CONNECTED_CASE",
    "AMENDS",
    "SUBSTITUTES",
    "REPEALS",
    "OMITS",
    "INSERTS",
)
STATUS_EDGE_TYPES: tuple[str, ...] = (
    "OVERRULES",
    "REPEALS",
    "OMITS",
    "AMENDS",
    "SUBSTITUTES",
    "INSERTS",
)
BLOCKING_EDGE_TYPES: frozenset[str] = frozenset({"OVERRULES", "REPEALS", "OMITS"})
ROUTINE_AMENDMENT_TYPES: frozenset[str] = frozenset({"AMENDS", "SUBSTITUTES", "INSERTS"})

DEFAULT_DEPTH = 1
DEFAULT_MAX_STATUTE = 6
DEFAULT_MAX_JUDGMENT = 6
DEFAULT_TIMEOUT_MS = 500
DEFAULT_CONSTRAINT_DEMOTION = 0.0  # Safe flag-only default; non-zero values are experimental.

_EDGE_DETAIL = text(
    """
    SELECT g.id, g.type, g.src_entity, g.dst_entity, g.valid_from, g.valid_to,
           g.provenance_doc_id, g.extraction_method, g.confidence,
           g.human_confirmed, g.verification_status,
           s.label AS src_label, s.ref_id AS src_ref_id,
           d.type AS dst_type, d.label AS dst_label, d.ref_id AS dst_ref_id
      FROM corpus.graph_edges g
      JOIN corpus.graph_entities s ON s.id = g.src_entity
      JOIN corpus.graph_entities d ON d.id = g.dst_entity
     WHERE g.id = ANY(CAST(:ids AS uuid[]))
    """
)

_INCOMING_STATUS = text(
    """
    SELECT g.id, g.type, g.dst_entity, g.valid_from, g.valid_to,
           g.provenance_doc_id, g.extraction_method, g.confidence,
           g.human_confirmed, g.verification_status,
           s.label AS src_label, s.ref_id AS src_ref_id
      FROM corpus.graph_edges g
      JOIN corpus.graph_entities s ON s.id = g.src_entity
     WHERE g.dst_entity = ANY(CAST(:dst_ids AS uuid[]))
       AND g.type = ANY(CAST(:types AS text[]))
    """
)

_ENTITIES_BY_KEYS = text(
    """
    SELECT id, type, key, label, ref_id
      FROM corpus.graph_entities
     WHERE (type = 'judgment' AND key = ANY(CAST(:judgment_keys AS text[])))
        OR (type = 'section' AND key = ANY(CAST(:section_keys AS text[])))
    """
)

_ENTITIES_BY_IDS = text(
    """
    SELECT id, type, key, label, ref_id
      FROM corpus.graph_entities
     WHERE id = ANY(CAST(:ids AS uuid[]))
    """
)

_DOC_CHUNKS = text(
    """
    SELECT DISTINCT ON (c.document_id)
           c.id AS chunk_id, c.document_id, c.text, c.locator, c.section_id,
           c.headnote_only, c.third_party, d.title, d.official_url, d.kind, d.retrieved_at
      FROM corpus.chunks c
      JOIN corpus.documents d ON d.id = c.document_id
     WHERE c.document_id = ANY(CAST(:doc_ids AS uuid[]))
       AND (CAST(:as_of AS date) IS NULL OR d.kind <> 'judgment' OR d.decided_on IS NULL
            OR d.decided_on <= CAST(:as_of AS date))
     ORDER BY c.document_id, c.headnote_only ASC, c.ordinal ASC
    """
)

_SECTION_CHUNKS = text(
    """
    SELECT DISTINCT ON (c.document_id, regexp_replace(upper(coalesce(c.section_id, '')), '[[:space:]-]', '', 'g'))
           c.id AS chunk_id, c.document_id, c.text, c.locator, c.section_id,
           c.headnote_only, c.third_party, d.title, d.official_url, d.kind, d.retrieved_at,
           regexp_replace(upper(coalesce(c.section_id, '')), '[[:space:]-]', '', 'g') AS norm_sec
      FROM corpus.chunks c
      JOIN corpus.documents d ON d.id = c.document_id
     WHERE c.document_id = ANY(CAST(:doc_ids AS uuid[]))
       AND c.section_id IS NOT NULL
     ORDER BY c.document_id, regexp_replace(upper(coalesce(c.section_id, '')), '[[:space:]-]', '', 'g'),
              c.ordinal ASC
    """
)


@dataclass(frozen=True)
class LegalStatusResult:
    blocking_flags: tuple[str, ...] = ()  # subset of {"overruled", "repealed", "conflict"}
    non_blocking_flags: tuple[str, ...] = ()  # subset of {"amended_since"}
    informational_edges: tuple[dict[str, Any], ...] = ()
    authoritative_edges: tuple[dict[str, Any], ...] = ()

    @property
    def all_flags(self) -> list[str]:
        return list(dict.fromkeys((*self.blocking_flags, *self.non_blocking_flags)))


@dataclass
class GraphExpansion:
    passages: list[Passage] = field(default_factory=list)
    demotions: dict[Key, float] = field(default_factory=dict)
    status_by_chunk: dict[uuid.UUID, LegalStatusResult] = field(default_factory=dict)
    seed_count: int = 0
    expanded_statutes: int = 0
    expanded_judgments: int = 0
    depth: int = DEFAULT_DEPTH
    latency_ms: int = 0
    timed_out: bool = False
    error: str | None = None

    def trace(self) -> dict[str, Any]:
        return {
            "enabled": True,
            "depth": self.depth,
            "seed_count": self.seed_count,
            "expanded_total": len(self.passages),
            "expanded_statutes": self.expanded_statutes,
            "expanded_judgments": self.expanded_judgments,
            "demoted_count": len(self.demotions),
            "flagged_count": sum(1 for s in self.status_by_chunk.values() if s.all_flags),
            "latency_ms": self.latency_ms,
            "timed_out": self.timed_out,
            "error": self.error,
        }


def is_authoritative_edge(
    *,
    edge_type: str,
    verification_status: str,
    human_confirmed: bool,
    extraction_method: str,
    confidence: float,
) -> bool:
    """Only verified, human-confirmed, or explicit source-metadata OVERRULES(1.0) establish status."""
    if verification_status == "verified" or human_confirmed:
        return True
    if edge_type == "OVERRULES" and extraction_method == "metadata" and confidence >= 1.0:
        return True
    return False


def evaluate_status_edges(
    edges: Sequence[dict[str, Any]],
    *,
    as_of: date | None = None,
) -> LegalStatusResult:
    """Pure legal-status evaluator implementing strict verification, temporal, and conflict rules."""
    effective_date = as_of or date.today()
    blocking: list[str] = []
    non_blocking: list[str] = []
    informational: list[dict[str, Any]] = []
    authoritative: list[dict[str, Any]] = []

    # Track authoritative effective dates/types to detect conflicting authoritative claims.
    seen_blocking_sources: dict[str, set[str]] = {}

    for e in edges:
        etype = str(e["type"])
        vstatus = str(e.get("verification_status") or "unverified")
        human = bool(e.get("human_confirmed"))
        method = str(e.get("extraction_method") or "")
        conf = float(e.get("confidence") or 0.0)
        valid_from: date | None = e.get("valid_from")
        valid_to: date | None = e.get("valid_to")

        summary = {
            "edgeId": str(e["id"]) if e.get("id") else None,
            "type": etype,
            "sourceLabel": e.get("src_label"),
            "provenanceDocId": str(e["provenance_doc_id"]) if e.get("provenance_doc_id") else None,
            "extractionMethod": method,
            "confidence": conf,
            "verificationStatus": vstatus,
            "humanConfirmed": human,
            "validFrom": valid_from.isoformat() if valid_from else None,
            "validTo": valid_to.isoformat() if valid_to else None,
        }

        if not is_authoritative_edge(
            edge_type=etype,
            verification_status=vstatus,
            human_confirmed=human,
            extraction_method=method,
            confidence=conf,
        ):
            # Unverified / needs_review edges NEVER emit blocking flags or demotion.
            informational.append(summary)
            continue

        authoritative.append(summary)

        # Temporal validity check.
        if valid_from is None:
            # Unknown effective date -> informational only, never established pre-D repeal/overruling.
            informational.append({**summary, "note": "missing_valid_from"})
            continue

        if valid_from > effective_date:
            # Authority was still in force on effective_date; attach non-blocking notice only.
            if "amended_since" not in non_blocking:
                non_blocking.append("amended_since")
            continue

        if valid_to is not None and effective_date >= valid_to:
            # Edge window ended before effective_date.
            continue

        # Effective on effective_date: separate routine amendments from blocking repeal/overruling.
        if etype == "OVERRULES":
            if "overruled" not in blocking:
                blocking.append("overruled")
            seen_blocking_sources.setdefault("overruled", set()).add(
                str(e.get("provenance_doc_id") or e.get("src_label") or "")
            )
        elif etype in {"REPEALS", "OMITS"}:
            if "repealed" not in blocking:
                blocking.append("repealed")
            seen_blocking_sources.setdefault("repealed", set()).add(
                str(e.get("provenance_doc_id") or e.get("src_label") or "")
            )
        elif etype in ROUTINE_AMENDMENT_TYPES:
            # Routine amendments NEVER auto-block or demote!
            pass

    # Conflict detection: if authoritative edges simultaneously claim active repeal/overruling AND
    # a later authoritative INSERTS/AMENDS on the same or later date without human resolution,
    # flag ``conflict`` (blocking, non-overridable per FR-TRUST-7/9).
    has_blocking_repeal = "repealed" in blocking
    has_post_repeal_amend = any(
        e["type"] in {"AMENDS", "SUBSTITUTES", "INSERTS"}
        and e.get("validFrom") is not None
        and any(
            b["type"] in {"REPEALS", "OMITS"}
            and b.get("validFrom") is not None
            and str(e["validFrom"]) >= str(b["validFrom"])
            for b in authoritative
        )
        for e in authoritative
    )
    if has_blocking_repeal and has_post_repeal_amend and "conflict" not in blocking:
        blocking.append("conflict")

    return LegalStatusResult(
        blocking_flags=tuple(blocking),
        non_blocking_flags=tuple(non_blocking),
        informational_edges=tuple(informational),
        authoritative_edges=tuple(authoritative),
    )


def _passage_entity_keys(
    conn: Connection,
    passages: Sequence[Passage],
) -> tuple[dict[uuid.UUID, tuple[str, str]], dict[str, uuid.UUID]]:
    """Map each public corpus passage's chunk_id to its graph entity ``(type, key)``."""
    doc_to_abbr = {doc_id: abbr for abbr, doc_id in statute_ids(conn).items()}
    chunk_to_ek: dict[uuid.UUID, tuple[str, str]] = {}
    for p in passages:
        if p.origin != CORPUS:
            continue
        if p.kind == "judgment":
            chunk_to_ek[p.chunk_id] = ("judgment", doc_key(p.document_id))
        elif p.section_id and p.document_id in doc_to_abbr:
            abbr = doc_to_abbr[p.document_id]
            chunk_to_ek[p.chunk_id] = ("section", section_label(abbr, p.section_id))
    return chunk_to_ek, {abbr: did for did, abbr in doc_to_abbr.items()}


def graph_legal_status(
    conn: Connection,
    passages: Sequence[Passage],
    law_as_of: date | None = None,
) -> dict[uuid.UUID, LegalStatusResult]:
    """Query verified Knowledge Graph legal status (FR-TRUST-7) for public corpus passages."""
    corpus_passages = [p for p in passages if p.origin == CORPUS]
    if not corpus_passages:
        return {}
    chunk_to_ek, _ = _passage_entity_keys(conn, corpus_passages)
    if not chunk_to_ek:
        return {}

    j_keys = list({k for t, k in chunk_to_ek.values() if t == "judgment"})
    s_keys = list({k for t, k in chunk_to_ek.values() if t == "section"})
    ent_rows = conn.execute(
        _ENTITIES_BY_KEYS,
        {"judgment_keys": j_keys, "section_keys": s_keys},
    ).all()
    ek_to_id = {(r.type, r.key): r.id for r in ent_rows}
    dst_ids = list({eid for ek in chunk_to_ek.values() if (eid := ek_to_id.get(ek)) is not None})
    if not dst_ids:
        return {}

    edge_rows = conn.execute(
        _INCOMING_STATUS,
        {"dst_ids": [str(i) for i in dst_ids], "types": list(STATUS_EDGE_TYPES)},
    ).mappings()
    by_dst: dict[uuid.UUID, list[dict[str, Any]]] = {}
    for r in edge_rows:
        by_dst.setdefault(r["dst_entity"], []).append(dict(r))

    out: dict[uuid.UUID, LegalStatusResult] = {}
    for chunk_id, ek in chunk_to_ek.items():
        eid = ek_to_id.get(ek)
        if eid is None or eid not in by_dst:
            continue
        out[chunk_id] = evaluate_status_edges(by_dst[eid], as_of=law_as_of)
    return out


def expand_and_constrain(
    conn: Connection,
    seed_passages: Sequence[Passage],
    law_as_of: date | None = None,
    *,
    depth: int = DEFAULT_DEPTH,
    max_statute: int = DEFAULT_MAX_STATUTE,
    max_judgment: int = DEFAULT_MAX_JUDGMENT,
    timeout_ms: int = DEFAULT_TIMEOUT_MS,
    constraint_demotion: float = DEFAULT_CONSTRAINT_DEMOTION,
) -> GraphExpansion:
    """FR-RES-3 GraphRAG expansion + constraint step (public corpus seeds ONLY, FR-CASE-6)."""
    started = time.perf_counter()
    # Hard FR-CASE-6 boundary: only public corpus passages may ever seed graph traversal.
    public_seeds = [p for p in seed_passages if p.origin == CORPUS][:10]
    if not public_seeds:
        return GraphExpansion(depth=depth)

    try:
        with conn.begin_nested():
            conn.execute(
                text("SELECT set_config('statement_timeout', :ms, true)"),
                {"ms": f"{timeout_ms}ms"},
            )
            chunk_to_ek, abbr_to_doc = _passage_entity_keys(conn, public_seeds)
            j_keys = list({k for t, k in chunk_to_ek.values() if t == "judgment"})
            s_keys = list({k for t, k in chunk_to_ek.values() if t == "section"})
            ent_rows = conn.execute(
                _ENTITIES_BY_KEYS,
                {"judgment_keys": j_keys, "section_keys": s_keys},
            ).all()
            ek_to_entity = {(r.type, r.key): r for r in ent_rows}

            seed_ids: list[uuid.UUID] = []
            seed_doc_by_eid: dict[uuid.UUID, uuid.UUID] = {}
            for p in public_seeds:
                ek = chunk_to_ek.get(p.chunk_id)
                if ek and ek in ek_to_entity:
                    eid = ek_to_entity[ek].id
                    if eid not in seed_doc_by_eid:
                        seed_ids.append(eid)
                        seed_doc_by_eid[eid] = p.document_id

            if not seed_ids:
                return GraphExpansion(
                    seed_count=0,
                    depth=depth,
                    latency_ms=round((time.perf_counter() - started) * 1000),
                )

            paths = walk(
                conn,
                seed_ids,
                EXPANSION_EDGE_TYPES,
                max_depth=depth,
                through=("section", "judgment"),
                cap=400,
            )
            if not paths:
                status_map = graph_legal_status(conn, public_seeds, law_as_of)
                demotions = _compute_demotions(public_seeds, status_map, constraint_demotion)
                return GraphExpansion(
                    demotions=demotions,
                    status_by_chunk=status_map,
                    seed_count=len(seed_ids),
                    depth=depth,
                    latency_ms=round((time.perf_counter() - started) * 1000),
                )

            end_ids = list({p.end for p in paths})
            edge_ids = list({p.edges[-1] for p in paths})
            end_entities = {
                r.id: r for r in conn.execute(_ENTITIES_BY_IDS, {"ids": [str(i) for i in end_ids]})
            }
            edge_details = {
                r["id"]: dict(r)
                for r in conn.execute(_EDGE_DETAIL, {"ids": [str(i) for i in edge_ids]}).mappings()
            }

            # Collect target statute sections and judgment documents (excluding seed docs already retrieved).
            seed_doc_ids = {p.document_id for p in public_seeds}
            seed_sec_pairs = {
                (p.document_id, (p.section_id or "").upper().replace("-", "").replace(" ", ""))
                for p in public_seeds
                if p.section_id
            }

            section_targets: list[tuple[uuid.UUID, str, dict[str, Any]]] = []
            judgment_targets: list[tuple[uuid.UUID, dict[str, Any]]] = []
            seen_sec_keys: set[tuple[uuid.UUID, str]] = set(seed_sec_pairs)
            seen_j_docs: set[uuid.UUID] = set(seed_doc_ids)

            for path in paths:
                ent = end_entities.get(path.end)
                ed = edge_details.get(path.edges[-1])
                if ent is None or ed is None:
                    continue
                prov = {
                    "graphDerived": True,
                    "edgeId": str(ed["id"]),
                    "edgeType": path.types[-1],
                    "direction": path.directions[-1],
                    "depth": path.depth,
                    "seedDocumentId": str(seed_doc_by_eid.get(path.start, "")),
                    "targetEntityId": str(ent.id),
                    "targetEntityLabel": ent.label,
                    "provenanceDocumentId": str(ed["provenance_doc_id"])
                    if ed.get("provenance_doc_id")
                    else None,
                    "extractionMethod": ed["extraction_method"],
                    "confidence": float(ed["confidence"]),
                    "verificationStatus": ed["verification_status"],
                    "humanConfirmed": bool(ed["human_confirmed"]),
                }
                if ent.type == "section" and ent.ref_id is not None:
                    # Extract normalized section number from entity key ("s.497 CrPC" -> "497").
                    parts = ent.key.split()
                    sec_part = parts[0] if parts else ""
                    sec_norm = (
                        sec_part.removeprefix("s.")
                        .removeprefix("Art.")
                        .replace("-", "")
                        .replace(" ", "")
                        .upper()
                    )
                    pair = (ent.ref_id, sec_norm)
                    if (
                        sec_norm
                        and pair not in seen_sec_keys
                        and len(section_targets) < max_statute
                    ):
                        seen_sec_keys.add(pair)
                        section_targets.append((ent.ref_id, sec_norm, prov))
                elif ent.type == "judgment" and ent.ref_id is not None:
                    if ent.ref_id not in seen_j_docs and len(judgment_targets) < max_judgment:
                        seen_j_docs.add(ent.ref_id)
                        judgment_targets.append((ent.ref_id, prov))

            expanded_passages: list[Passage] = []
            expanded_s = 0
            expanded_j = 0

            if section_targets:
                s_doc_ids = list({str(did) for did, _, _ in section_targets})
                sec_rows = {
                    (r["document_id"], r["norm_sec"]): dict(r)
                    for r in conn.execute(_SECTION_CHUNKS, {"doc_ids": s_doc_ids}).mappings()
                }
                for did, sec_norm, prov in section_targets:
                    row = sec_rows.get((did, sec_norm))
                    if row is None:
                        continue
                    row.pop("norm_sec", None)
                    expanded_passages.append(Passage(origin=CORPUS, graph_provenance=prov, **row))
                    expanded_s += 1

            if judgment_targets:
                j_doc_ids = [str(did) for did, _ in judgment_targets]
                j_rows = {
                    r["document_id"]: dict(r)
                    for r in conn.execute(
                        _DOC_CHUNKS, {"doc_ids": j_doc_ids, "as_of": law_as_of}
                    ).mappings()
                }
                for did, prov in judgment_targets:
                    row = j_rows.get(did)
                    if row is None:
                        continue
                    expanded_passages.append(Passage(origin=CORPUS, graph_provenance=prov, **row))
                    expanded_j += 1

            all_corpus = [*public_seeds, *expanded_passages]
            status_map = graph_legal_status(conn, all_corpus, law_as_of)
            demotions = _compute_demotions(all_corpus, status_map, constraint_demotion)

            return GraphExpansion(
                passages=expanded_passages,
                demotions=demotions,
                status_by_chunk=status_map,
                seed_count=len(seed_ids),
                expanded_statutes=expanded_s,
                expanded_judgments=expanded_j,
                depth=depth,
                latency_ms=round((time.perf_counter() - started) * 1000),
            )
    except SQLAlchemyError as exc:
        msg = str(exc).lower()
        is_timeout = "statement timeout" in msg or "canceling statement" in msg
        return GraphExpansion(
            depth=depth,
            latency_ms=round((time.perf_counter() - started) * 1000),
            timed_out=is_timeout,
            error="timeout" if is_timeout else type(exc).__name__,
        )


def _compute_demotions(
    passages: Sequence[Passage],
    status_map: dict[uuid.UUID, LegalStatusResult],
    constraint_demotion: float,
) -> dict[Key, float]:
    if constraint_demotion <= 0.0:
        return {}
    out: dict[Key, float] = {}
    for p in passages:
        st = status_map.get(p.chunk_id)
        if st and st.blocking_flags:
            out[(p.origin, p.chunk_id)] = constraint_demotion
    return out
