"""token counts of LLM calls"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("ai_request", sa.Column("output_tokens", sa.Integer(), nullable=True))
    op.add_column("ai_request", sa.Column("cache_read_tokens", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("ai_request", "cache_read_tokens")
    op.drop_column("ai_request", "output_tokens")
