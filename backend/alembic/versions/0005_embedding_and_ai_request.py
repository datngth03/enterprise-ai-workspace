"""embedding and ai_request"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "ai_request",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("purpose", sa.Text(), nullable=False),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=True),
        sa.Column("cost_usd", sa.Numeric(precision=12, scale=6), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("error_code", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("status IN ('success', 'failure')", name=op.f("ck_ai_request_status")),
        sa.ForeignKeyConstraint(
            ["organization_id", "user_id"],
            ["app_user.organization_id", "app_user.id"],
            name=op.f("fk_ai_request_organization_id_user_id"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ai_request")),
    )
    op.create_index(
        op.f("ix_ai_request_organization_id_created_at"),
        "ai_request",
        ["organization_id", "created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_ai_request_user_id_created_at"),
        "ai_request",
        ["user_id", "created_at"],
        unique=False,
    )

    # Chunks made before this migration have no vector and SQL cannot compute one. Remove them and
    # mark their documents as failed, so that people can see them and process them again.
    op.execute(
        "UPDATE document_version SET status = 'failed', error_code = 'embedding_missing'"
        " WHERE id IN (SELECT document_version_id FROM document_chunk)"
    )
    op.execute("DELETE FROM document_chunk")
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.add_column("document_chunk", sa.Column("embedding", Vector(1024), nullable=False))
    op.add_column("document_chunk", sa.Column("embedding_model", sa.Text(), nullable=False))


def downgrade() -> None:
    op.drop_column("document_chunk", "embedding_model")
    op.drop_column("document_chunk", "embedding")
    op.execute("DROP EXTENSION vector")
    op.drop_index(op.f("ix_ai_request_user_id_created_at"), table_name="ai_request")
    op.drop_index(op.f("ix_ai_request_organization_id_created_at"), table_name="ai_request")
    op.drop_table("ai_request")
