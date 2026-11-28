"""temporal data layer (#275, PRD §10 option (b), FR-TEMP-1..6)

corpus.amendment_events: which amending act changed which section, how, from when, and where that
is written down. corpus.section_versions: the full text of every curated version of a section with
its validity period. A superseded version is never deleted (FR-TEMP-1): a trigger refuses DELETE.
Both are loaded from the curation YAML by caseguard_ai.temporal, not from a corpus dump.

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-29 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_STATUS = "verification_status IN ('verified', 'needs_review', 'unverified')"

_NO_DELETE_FN = """
CREATE FUNCTION corpus.section_versions_no_delete() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'corpus.section_versions rows are never deleted (FR-TEMP-1)';
END;
$$
"""

_NO_DELETE_TRIGGER = """
CREATE TRIGGER section_versions_no_delete
BEFORE DELETE ON corpus.section_versions
FOR EACH ROW EXECUTE FUNCTION corpus.section_versions_no_delete()
"""


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column(
            "created_at",
            sa.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    ]


def upgrade() -> None:
    op.create_table(
        "amendment_events",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("act_code", sa.Text(), nullable=False),
        sa.Column("event_key", sa.Text(), nullable=False),
        sa.Column("section_id", sa.Text(), nullable=False),
        sa.Column("change_type", sa.Text(), nullable=False),
        sa.Column("amending_act_title", sa.Text(), nullable=False),
        sa.Column("amending_document_id", sa.UUID(), nullable=True),
        sa.Column("commencement_date", sa.Date(), nullable=True),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column(
            "extraction_method", sa.Text(), server_default=sa.text("'human'"), nullable=False
        ),
        sa.Column(
            "needs_confirmation", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column("human_confirmed", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column(
            "verification_status",
            sa.Text(),
            server_default=sa.text("'unverified'"),
            nullable=False,
        ),
        sa.Column("last_verified_on", sa.Date(), nullable=True),
        sa.Column(
            "provenance",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        *_timestamps(),
        sa.CheckConstraint(
            "change_type IN ('amend', 'substitute', 'insert', 'omit', 'repeal')",
            name="amendment_events_change_type_check",
        ),
        sa.CheckConstraint(
            "extraction_method IN ('metadata', 'regex', 'human')",
            name="amendment_events_extraction_method_check",
        ),
        sa.CheckConstraint(_STATUS, name="amendment_events_verification_status_check"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("act_code", "event_key", name="amendment_events_act_event_key"),
        schema="corpus",
    )
    op.create_index(
        "amendment_events_section_idx",
        "amendment_events",
        ["act_code", "section_id"],
        unique=False,
        schema="corpus",
    )
    op.create_table(
        "section_versions",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("act_code", sa.Text(), nullable=False),
        sa.Column("section_id", sa.Text(), nullable=False),
        sa.Column("heading", sa.Text(), nullable=True),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("valid_from", sa.Date(), nullable=False),
        sa.Column("valid_to", sa.Date(), nullable=True),
        sa.Column(
            "recorded_at",
            sa.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("is_current", sa.Boolean(), nullable=False),
        sa.Column("introduced_by", sa.Text(), nullable=True),
        sa.Column(
            "verification_status",
            sa.Text(),
            server_default=sa.text("'unverified'"),
            nullable=False,
        ),
        sa.Column("last_verified_on", sa.Date(), nullable=True),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column("source_document_id", sa.UUID(), nullable=True),
        sa.Column(
            "provenance",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        *_timestamps(),
        sa.CheckConstraint(
            "valid_to IS NULL OR valid_to > valid_from", name="section_versions_period_check"
        ),
        sa.CheckConstraint(
            "is_current = (valid_to IS NULL)", name="section_versions_current_check"
        ),
        sa.CheckConstraint(_STATUS, name="section_versions_verification_status_check"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "act_code", "section_id", "valid_from", name="section_versions_identity_key"
        ),
        schema="corpus",
    )
    op.create_index(
        "section_versions_one_current_idx",
        "section_versions",
        ["act_code", "section_id"],
        unique=True,
        schema="corpus",
        postgresql_where=sa.text("is_current"),
    )
    op.execute(_NO_DELETE_FN)
    op.execute(_NO_DELETE_TRIGGER)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS section_versions_no_delete ON corpus.section_versions")
    op.execute("DROP FUNCTION IF EXISTS corpus.section_versions_no_delete()")
    op.drop_index(
        "section_versions_one_current_idx", table_name="section_versions", schema="corpus"
    )
    op.drop_table("section_versions", schema="corpus")
    op.drop_index("amendment_events_section_idx", table_name="amendment_events", schema="corpus")
    op.drop_table("amendment_events", schema="corpus")
