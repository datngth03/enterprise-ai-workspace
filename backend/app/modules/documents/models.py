import uuid
from datetime import datetime
from enum import StrEnum

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    SmallInteger,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, CreatedAt, UuidPk
from app.modules.ai_gateway.contracts import EMBEDDING_DIMENSIONS


class DocumentStatus(StrEnum):
    UPLOADED = "uploaded"
    PROCESSING = "processing"
    READY = "ready"
    FAILED = "failed"


class Document(Base):
    """What a document is and who may see it. Its file and text belong to a version."""

    __tablename__ = "document"
    __table_args__ = (
        UniqueConstraint("organization_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "department_id"],
            ["department.organization_id", "department.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "created_by"],
            ["app_user.organization_id", "app_user.id"],
        ),
        CheckConstraint("classification BETWEEN 0 AND 3", name="classification"),
        Index(None, "organization_id", "department_id"),
    )

    id: Mapped[UuidPk]
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organization.id"))
    department_id: Mapped[uuid.UUID | None]  # NULL: the whole company
    title: Mapped[str] = mapped_column(Text)
    classification: Mapped[int] = mapped_column(SmallInteger)
    created_by: Mapped[uuid.UUID]
    created_at: Mapped[CreatedAt]
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DocumentVersion(Base):
    __tablename__ = "document_version"
    __table_args__ = (
        UniqueConstraint("organization_id", "id"),
        UniqueConstraint("document_id", "version_no"),
        ForeignKeyConstraint(
            ["organization_id", "document_id"],
            ["document.organization_id", "document.id"],
        ),
        CheckConstraint("status IN ('uploaded', 'processing', 'ready', 'failed')", name="status"),
        # At most one current version per document.
        Index(
            "uq_document_version_current",
            "document_id",
            unique=True,
            postgresql_where=text("is_current"),
        ),
    )

    id: Mapped[UuidPk]
    organization_id: Mapped[uuid.UUID]
    document_id: Mapped[uuid.UUID]
    version_no: Mapped[int] = mapped_column(Integer)
    is_current: Mapped[bool]
    file_name: Mapped[str] = mapped_column(Text)
    mime_type: Mapped[str] = mapped_column(Text)
    size_bytes: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(Text)
    storage_key: Mapped[str] = mapped_column(Text, unique=True)
    status: Mapped[str] = mapped_column(Text)
    error_code: Mapped[str | None] = mapped_column(Text)
    page_count: Mapped[int | None] = mapped_column(Integer)
    processing_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[CreatedAt]


class DocumentChunk(Base):
    """A searchable piece of a version. Who may read it is decided by its document, always."""

    __tablename__ = "document_chunk"
    __table_args__ = (
        UniqueConstraint("document_version_id", "ordinal"),
        ForeignKeyConstraint(
            ["organization_id", "document_version_id"],
            ["document_version.organization_id", "document_version.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint("page_from <= page_to", name="pages"),
        Index(None, "organization_id"),
    )

    id: Mapped[UuidPk]
    organization_id: Mapped[uuid.UUID]
    document_version_id: Mapped[uuid.UUID]
    ordinal: Mapped[int] = mapped_column(Integer)
    page_from: Mapped[int | None] = mapped_column(Integer)  # PDF only
    page_to: Mapped[int | None] = mapped_column(Integer)
    heading: Mapped[str | None] = mapped_column(Text)
    content: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIMENSIONS), deferred=True)
    embedding_model: Mapped[str] = mapped_column(Text)
