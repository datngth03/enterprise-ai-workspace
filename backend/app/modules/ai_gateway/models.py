import uuid
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import CheckConstraint, ForeignKeyConstraint, Index, Integer, Numeric, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, CreatedAt, UuidPk


class Purpose(StrEnum):
    INDEX_DOCUMENT = "index_document"
    SEARCH = "search"
    ANSWER_QUESTION = "answer_question"


class AiRequest(Base):
    """One call to an AI provider: who caused it, what it cost, how it ended. Never the text."""

    __tablename__ = "ai_request"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "user_id"], ["app_user.organization_id", "app_user.id"]
        ),
        CheckConstraint("status IN ('success', 'failure')", name="status"),
        Index(None, "organization_id", "created_at"),
        Index(None, "user_id", "created_at"),
    )

    id: Mapped[UuidPk]
    organization_id: Mapped[uuid.UUID]
    user_id: Mapped[uuid.UUID]
    purpose: Mapped[str] = mapped_column(Text)
    provider: Mapped[str] = mapped_column(Text)
    model: Mapped[str] = mapped_column(Text)
    # Token counts are empty when the provider never answered.
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    cache_read_tokens: Mapped[int | None] = mapped_column(Integer)
    # An estimate from our own price list. The provider's invoice is the truth.
    cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 6))
    latency_ms: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(Text)
    error_code: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[CreatedAt]
