"""document chunk"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "document_chunk",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("document_version_id", sa.Uuid(), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("page_from", sa.Integer(), nullable=True),
        sa.Column("page_to", sa.Integer(), nullable=True),
        sa.Column("heading", sa.Text(), nullable=True),
        sa.Column("content", sa.Text(), nullable=False),
        sa.CheckConstraint("page_from <= page_to", name=op.f("ck_document_chunk_pages")),
        sa.ForeignKeyConstraint(
            ["organization_id", "document_version_id"],
            ["document_version.organization_id", "document_version.id"],
            name=op.f("fk_document_chunk_organization_id_document_version_id"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_document_chunk")),
        sa.UniqueConstraint(
            "document_version_id",
            "ordinal",
            name=op.f("uq_document_chunk_document_version_id_ordinal"),
        ),
    )
    op.create_index(
        op.f("ix_document_chunk_organization_id"),
        "document_chunk",
        ["organization_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_document_chunk_organization_id"), table_name="document_chunk")
    op.drop_table("document_chunk")
