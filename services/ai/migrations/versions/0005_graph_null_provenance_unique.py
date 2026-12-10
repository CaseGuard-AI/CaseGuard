"""Prevent duplicate NULL-provenance rows in corpus.graph_edges (plan 0093, FR-GRAPH-1/2).

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-11 00:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index(
        "graph_edges_null_provenance_key",
        "graph_edges",
        ["type", "src_entity", "dst_entity"],
        unique=True,
        schema="corpus",
        postgresql_where=sa.text("provenance_doc_id IS NULL"),
    )


def downgrade() -> None:
    op.drop_index("graph_edges_null_provenance_key", table_name="graph_edges", schema="corpus")
