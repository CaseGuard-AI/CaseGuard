"""Table definitions for the schemas services/ai owns: ``corpus`` and ``ai`` (ADR-0002).

The Alembic migrations in ``services/ai/migrations`` create these tables. This module is the
SQLAlchemy Core view of them for the loader, ingestion and retrieval. ``tests/test_migrations.py``
checks that the two never drift apart.

- ``corpus`` is the shared, public legal corpus. It is what a corpus dump contains (#154).
- ``ai`` is private to each machine: answer traces, citations and the trust store, and the
  chunks of users' case files (#145). It is never dumped or shared.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Computed,
    Date,
    Double,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    SmallInteger,
    Table,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TSVECTOR, UUID
from sqlalchemy.types import TIMESTAMP

EMBEDDING_DIMS = 1024  # bge-m3 (PRD §8.2)
FTS_CONFIG = "english"  # M1 questions are English; recorded in corpus_meta (#154)

STATUSES = ("verified", "needs_review", "unverified")  # PRD §7.2
FLAGS = (
    # blocking
    "overruled",
    "repealed",
    "superseded_version",
    "conflict",
    # non-blocking
    "stale",
    "third_party_source",
    "headnote_only",
    "amended_since",
)
DOCUMENT_KINDS = ("statute", "judgment", "rule", "other")  # ai.v1 Source.kind
# The P0 graph taxonomy (PRD §9.2, ai.v1 GraphEntityType / GraphEdgeType).
ENTITY_TYPES = ("statute", "section", "judgment", "court", "amendment_act")
EDGE_TYPES = (
    "CITES_SECTION",
    "CITES_JUDGMENT",
    "AMENDS",
    "SUBSTITUTES",
    "INSERTS",
    "OMITS",
    "REPEALS",
    "OVERRULES",
    "CONNECTED_CASE",
)
EXTRACTION_METHODS = ("metadata", "regex", "human")  # ai.v1 EdgeProvenance.extractionMethod

metadata = MetaData()


def _id() -> Column[uuid.UUID]:
    return Column(
        "id", UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )


def _now() -> Column[datetime]:
    return Column(
        "created_at", TIMESTAMP(timezone=True), nullable=False, server_default=text("now()")
    )


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _tsv() -> Column[Any]:
    return Column(
        "tsv",
        TSVECTOR,
        Computed(f"to_tsvector('{FTS_CONFIG}'::regconfig, text)", persisted=True),
        nullable=False,
    )


# ── corpus ──────────────────────────────────────────────────────────────────────────────────

documents = Table(
    "documents",
    metadata,
    # The ai.v1 Source.id. The collector's own id stays unique alongside it.
    _id(),
    Column("collector_id", Text, nullable=False, unique=True),
    Column("source_key", Text, nullable=False),
    Column("kind", Text, nullable=False),
    Column("title", Text, nullable=False),
    Column("citation", Text),
    Column("case_number", Text),
    Column("court", Text),
    Column("matter_type", Text),
    Column("decided_on", Date),
    Column("language", Text, nullable=False, server_default=text("'en'")),
    # Provenance (NFR-1): every record traces to a real source URL.
    Column("official_url", Text, nullable=False),
    Column("document_file_url", Text),
    Column("retrieved_at", TIMESTAMP(timezone=True)),
    Column("source_tier", SmallInteger, nullable=False, server_default=text("1")),
    Column("third_party", Boolean, nullable=False, server_default=text("false")),
    Column("headnote_only", Boolean, nullable=False, server_default=text("false")),
    Column("snapshot", Text),  # "<partition>@<date>" it was loaded from (#152)
    Column("extraction_status", Text),
    Column("full_text", Text, nullable=False),
    Column("summary", Text),
    Column("content_hash", Text, nullable=False, unique=True),
    # Case taxonomy, filled once the supervisor agrees the labels (handoff §3).
    Column("area", Text),
    Column("subcategory", Text),
    Column("proceeding_type", Text),
    Column("raw", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    _now(),
    Column("updated_at", TIMESTAMP(timezone=True), nullable=False, server_default=text("now()")),
    CheckConstraint(_in("kind", DOCUMENT_KINDS), name="documents_kind_check"),
    CheckConstraint("source_tier IN (1, 2)", name="documents_source_tier_check"),
    Index("documents_source_key_idx", "source_key"),
    schema="corpus",
)

chunks = Table(
    "chunks",
    metadata,
    _id(),
    Column(
        "document_id",
        UUID(as_uuid=True),
        ForeignKey("corpus.documents.id", ondelete="CASCADE"),
        nullable=False,
    ),
    Column("ordinal", Integer, nullable=False),
    Column("locator", Text),  # "s. 302", "s. 497(2)", "para 14"
    Column("section_id", Text),  # chunks never cross a section (PRD §8.2)
    Column("text", Text, nullable=False),
    Column("token_count", Integer, nullable=False),
    # Copied from the document so retrieval can filter and label without a join (PRD §8.2).
    Column("headnote_only", Boolean, nullable=False, server_default=text("false")),
    Column("third_party", Boolean, nullable=False, server_default=text("false")),
    Column("chunker_version", Text, nullable=False),
    Column("embedding", Vector(EMBEDDING_DIMS)),  # filled by ingestion (#18)
    _tsv(),
    _now(),
    UniqueConstraint("document_id", "ordinal", name="chunks_document_ordinal_key"),
    Index("chunks_document_id_idx", "document_id"),
    Index(
        "chunks_embedding_hnsw_idx",
        "embedding",
        postgresql_using="hnsw",
        postgresql_ops={"embedding": "vector_cosine_ops"},
    ),
    Index("chunks_tsv_idx", "tsv", postgresql_using="gin"),
    schema="corpus",
)

# One row: the settings the embedded corpus was built with. Retrieval refuses a query-side model
# that differs (data-storage spec §4), and a dump's manifest copies this row.
corpus_meta = Table(
    "corpus_meta",
    metadata,
    Column("id", SmallInteger, primary_key=True, server_default=text("1")),
    Column("embedding_model", Text),
    Column("embedding_revision", Text),
    Column("embedding_dims", Integer, nullable=False, server_default=text(str(EMBEDDING_DIMS))),
    Column("embedding_normalized", Boolean),
    Column("chunker_version", Text),
    Column("chunker_settings", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    Column("fts_config", Text, nullable=False, server_default=text(f"'{FTS_CONFIG}'")),
    Column("input_snapshots", JSONB, nullable=False, server_default=text("'[]'::jsonb")),
    Column("built_at", TIMESTAMP(timezone=True)),
    CheckConstraint("id = 1", name="corpus_meta_single_row"),
    schema="corpus",
)

# The knowledge graph (PRD §9.1, ADR-0003, #210). Derived from corpus.documents by
# caseguard_ai.graph.build, so it is not part of a corpus dump: rebuild it after a restore.
#
# An entity is a corpus record (``ref_table``/``ref_id``) or something only named in the text,
# such as an unresolved citation or a statute section. ``key`` makes the build idempotent.
graph_entities = Table(
    "graph_entities",
    metadata,
    _id(),
    Column("type", Text, nullable=False),
    Column("ref_table", Text),  # "documents" when the entity is (or belongs to) a corpus record
    Column("ref_id", UUID(as_uuid=True)),  # no FK: a dump restore truncates the graph too
    Column("label", Text, nullable=False),  # "2019 SCMR 984", "s.497 CrPC"
    Column("key", Text, nullable=False),  # "doc:<uuid>", "cite:2019 SCMR 984", "s.497 CrPC"
    _now(),
    CheckConstraint(_in("type", ENTITY_TYPES), name="graph_entities_type_check"),
    UniqueConstraint("type", "key", name="graph_entities_type_key_key"),
    Index("graph_entities_ref_id_idx", "ref_id"),
    schema="corpus",
)

# Every edge carries its provenance (FR-GRAPH-1): the document it came from, how, and how sure.
# OVERRULES edges only from explicit metadata or a human (§9.2), never inferred.
graph_edges = Table(
    "graph_edges",
    metadata,
    _id(),
    Column("type", Text, nullable=False),
    Column(
        "src_entity",
        UUID(as_uuid=True),
        ForeignKey("corpus.graph_entities.id", ondelete="CASCADE"),
        nullable=False,
    ),
    Column(
        "dst_entity",
        UUID(as_uuid=True),
        ForeignKey("corpus.graph_entities.id", ondelete="CASCADE"),
        nullable=False,
    ),
    Column("valid_from", Date),
    Column("valid_to", Date),
    Column("recorded_at", TIMESTAMP(timezone=True), nullable=False, server_default=text("now()")),
    Column(
        "provenance_doc_id",
        UUID(as_uuid=True),
        ForeignKey("corpus.documents.id", ondelete="CASCADE"),
    ),
    Column("extraction_method", Text, nullable=False),
    Column("confidence", Double, nullable=False),
    Column("human_confirmed", Boolean, nullable=False, server_default=text("false")),
    Column("verification_status", Text, nullable=False, server_default=text("'unverified'")),
    CheckConstraint(_in("type", EDGE_TYPES), name="graph_edges_type_check"),
    CheckConstraint(
        _in("extraction_method", EXTRACTION_METHODS), name="graph_edges_extraction_method_check"
    ),
    CheckConstraint("confidence >= 0 AND confidence <= 1", name="graph_edges_confidence_check"),
    CheckConstraint(
        _in("verification_status", STATUSES), name="graph_edges_verification_status_check"
    ),
    # One edge per relation and source document: what makes a re-run of the build a no-op.
    UniqueConstraint(
        "type", "src_entity", "dst_entity", "provenance_doc_id", name="graph_edges_identity_key"
    ),
    Index("graph_edges_src_entity_idx", "src_entity"),
    Index("graph_edges_dst_entity_idx", "dst_entity"),
    Index("graph_edges_type_idx", "type"),
    Index(
        "graph_edges_null_provenance_key",
        "type",
        "src_entity",
        "dst_entity",
        unique=True,
        postgresql_where=text("provenance_doc_id IS NULL"),
    ),
    schema="corpus",
)

# The temporal data layer (#275, PRD §10 option (b), FR-TEMP-1..6), loaded from the curation
# YAML by caseguard_ai.temporal (docs/engineering/temporal-curation.md). Not part of a corpus dump: the YAML
# in git is the source, so reload it after a restore. No foreign keys into corpus.documents for
# the same reason as graph_entities.ref_id: a dump restore truncates the documents.
CHANGE_TYPES = ("amend", "substitute", "insert", "omit", "repeal")

# One row per change an amending act made to one section (FR-TEMP-2). ``event_key`` is the
# curator's stable id for the event, unique within the act, so a reload is an upsert.
amendment_events = Table(
    "amendment_events",
    metadata,
    _id(),
    Column("act_code", Text, nullable=False),  # "PPC", "CrPC": the amended (principal) act
    Column("event_key", Text, nullable=False),
    Column("section_id", Text, nullable=False),  # the corpus.chunks.section_id scheme
    Column("change_type", Text, nullable=False),
    Column("amending_act_title", Text, nullable=False),
    Column("amending_document_id", UUID(as_uuid=True)),  # the amending act in corpus, if loaded
    Column("commencement_date", Date),  # NULL: not known yet, so needs_confirmation
    Column("source_url", Text, nullable=False),  # NFR-1: where the amending act is published
    Column("extraction_method", Text, nullable=False, server_default=text("'human'")),
    Column("needs_confirmation", Boolean, nullable=False, server_default=text("false")),
    Column("human_confirmed", Boolean, nullable=False, server_default=text("false")),
    Column("verification_status", Text, nullable=False, server_default=text("'unverified'")),
    Column("last_verified_on", Date),
    Column("provenance", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    _now(),
    Column("updated_at", TIMESTAMP(timezone=True), nullable=False, server_default=text("now()")),
    CheckConstraint(_in("change_type", CHANGE_TYPES), name="amendment_events_change_type_check"),
    CheckConstraint(
        _in("extraction_method", EXTRACTION_METHODS),
        name="amendment_events_extraction_method_check",
    ),
    CheckConstraint(
        _in("verification_status", STATUSES), name="amendment_events_verification_status_check"
    ),
    UniqueConstraint("act_code", "event_key", name="amendment_events_act_event_key"),
    Index("amendment_events_section_idx", "act_code", "section_id"),
    schema="corpus",
)

# The full text of every curated version of a section (FR-TEMP-1, FR-TEMP-3). The period is
# half-open, [valid_from, valid_to): valid_to is the day the next version (or the repeal) took
# effect, NULL while the version is in force. A trigger refuses DELETE, so superseded versions
# stay; the loader keeps periods ordered and non-overlapping.
section_versions = Table(
    "section_versions",
    metadata,
    _id(),
    Column("act_code", Text, nullable=False),
    Column("section_id", Text, nullable=False),
    Column("heading", Text),
    Column("text", Text, nullable=False),
    Column("valid_from", Date, nullable=False),
    Column("valid_to", Date),
    Column("recorded_at", TIMESTAMP(timezone=True), nullable=False, server_default=text("now()")),
    Column("is_current", Boolean, nullable=False),
    Column("introduced_by", Text),  # the amendment_events.event_key that made this version
    Column("verification_status", Text, nullable=False, server_default=text("'unverified'")),
    Column("last_verified_on", Date),
    Column("source_url", Text, nullable=False),
    Column("source_document_id", UUID(as_uuid=True)),
    Column("provenance", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    _now(),
    Column("updated_at", TIMESTAMP(timezone=True), nullable=False, server_default=text("now()")),
    CheckConstraint(
        "valid_to IS NULL OR valid_to > valid_from", name="section_versions_period_check"
    ),
    CheckConstraint("is_current = (valid_to IS NULL)", name="section_versions_current_check"),
    CheckConstraint(
        _in("verification_status", STATUSES), name="section_versions_verification_status_check"
    ),
    UniqueConstraint("act_code", "section_id", "valid_from", name="section_versions_identity_key"),
    Index(
        "section_versions_one_current_idx",
        "act_code",
        "section_id",
        unique=True,
        postgresql_where=text("is_current"),
    ),
    schema="corpus",
)

# ── ai ──────────────────────────────────────────────────────────────────────────────────────

# What retrieval saw for one question (FR-RES-2): both ranked lists before fusion, and after.
# Never the question text: apps/api keeps the audit record (FR-TRUST-12).
answer_traces = Table(
    "answer_traces",
    metadata,
    Column("request_id", UUID(as_uuid=True), primary_key=True),
    Column("answerable", Boolean, nullable=False),
    Column("dense", JSONB, nullable=False, server_default=text("'[]'::jsonb")),
    Column("sparse", JSONB, nullable=False, server_default=text("'[]'::jsonb")),
    Column("fused", JSONB, nullable=False, server_default=text("'[]'::jsonb")),
    Column("reranked", JSONB, nullable=False, server_default=text("'[]'::jsonb")),
    Column("models", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    Column("provider", Text),
    Column("latency_ms", Integer),
    _now(),
    schema="ai",
)

# No foreign key into corpus: restoring a corpus dump truncates corpus (#154), and the existence
# check (FR-TRUST-9) already proved the source existed when the citation was written.
citations = Table(
    "citations",
    metadata,
    _id(),
    Column(
        "request_id",
        UUID(as_uuid=True),
        ForeignKey("ai.answer_traces.request_id", ondelete="CASCADE"),
        nullable=False,
    ),
    Column("source_id", UUID(as_uuid=True), nullable=False),
    Column("chunk_id", UUID(as_uuid=True)),
    Column("claim", Text, nullable=False),
    Column("locator", Text),
    Column("quote", Text),  # verbatim, in the source's language (FR-RES-10)
    Column("quote_language", Text),
    _now(),
    Index("citations_request_id_idx", "request_id"),
    schema="ai",
)

# The single trust store (FR-TRUST-10): one current verification per citation. Every reader
# takes the status from here and never recomputes or caches it.
verifications = Table(
    "verifications",
    metadata,
    Column(
        "citation_id",
        UUID(as_uuid=True),
        ForeignKey("ai.citations.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column("status", Text, nullable=False),
    Column("flags", ARRAY(Text), nullable=False, server_default=text("'{}'::text[]")),
    Column("checks", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    Column(
        "last_verified_at",
        TIMESTAMP(timezone=True),
        nullable=False,
        server_default=text("now()"),
    ),
    Column("verifier_version", Text, nullable=False),
    CheckConstraint(_in("status", STATUSES), name="verifications_status_check"),
    CheckConstraint(
        f"flags <@ ARRAY[{', '.join(repr(f) for f in FLAGS)}]::text[]",
        name="verifications_flags_check",
    ),
    schema="ai",
)

# Chunks of a user's own case files (#145, data-storage spec §6). They live in ai, never in
# corpus, so a corpus dump can never contain them. Filled once uploads exist (#101).
case_chunks = Table(
    "case_chunks",
    metadata,
    _id(),
    Column("user_id", UUID(as_uuid=True), nullable=False),
    Column("case_id", UUID(as_uuid=True), nullable=False),
    Column("document_id", UUID(as_uuid=True), nullable=False),  # app.documents, owned by apps/api
    Column("ordinal", Integer, nullable=False),
    Column("locator", Text),
    Column("text", Text, nullable=False),
    Column("token_count", Integer, nullable=False),
    Column("chunker_version", Text, nullable=False),
    Column("embedding", Vector(EMBEDDING_DIMS)),
    _tsv(),
    _now(),
    UniqueConstraint("document_id", "ordinal", name="case_chunks_document_ordinal_key"),
    # Scope is applied in SQL on these two columns (FR-CASE-6).
    Index("case_chunks_scope_idx", "user_id", "case_id"),
    Index(
        "case_chunks_embedding_hnsw_idx",
        "embedding",
        postgresql_using="hnsw",
        postgresql_ops={"embedding": "vector_cosine_ops"},
    ),
    Index("case_chunks_tsv_idx", "tsv", postgresql_using="gin"),
    schema="ai",
)

INGESTION_STATES = ("queued", "running", "done", "flagged", "failed")  # ai.v1 IngestionState

# One row per uploaded document (#253, ADR-0010): its current attempt, state, stage log and
# flags, so getIngestion answers the same after a restart. A newer attempt overwrites the row.
ingestions = Table(
    "ingestions",
    metadata,
    Column("document_id", UUID(as_uuid=True), primary_key=True),  # app.documents
    Column("attempt", Integer, nullable=False),
    Column("user_id", UUID(as_uuid=True), nullable=False),
    Column("case_id", UUID(as_uuid=True), nullable=False),
    Column("storage_key", Text, nullable=False),
    Column("media_type", Text, nullable=False),
    Column("filename", Text, nullable=False),  # for logs only, never a path
    Column("state", Text, nullable=False, server_default=text("'queued'")),
    Column("stages", JSONB, nullable=False, server_default=text("'[]'::jsonb")),
    Column("flags", JSONB, nullable=False, server_default=text("'[]'::jsonb")),
    Column("error", Text),
    Column("retryable", Boolean, nullable=False, server_default=text("false")),
    Column("pages", Integer),
    Column("chunk_count", Integer),
    _now(),
    Column("updated_at", TIMESTAMP(timezone=True), nullable=False, server_default=text("now()")),
    CheckConstraint("attempt >= 1", name="ingestions_attempt_check"),
    CheckConstraint(_in("state", INGESTION_STATES), name="ingestions_state_check"),
    Index("ingestions_state_idx", "state", "created_at"),  # the queue order (claim)
    schema="ai",
)
