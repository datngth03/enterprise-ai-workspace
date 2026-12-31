import uuid

from sqlalchemy import ForeignKey, Text, UniqueConstraint, true
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, CreatedAt, UuidPk


class Organization(Base):
    """A tenant: one customer company."""

    __tablename__ = "organization"

    id: Mapped[UuidPk]
    name: Mapped[str] = mapped_column(Text)
    slug: Mapped[str] = mapped_column(Text, unique=True)
    is_active: Mapped[bool] = mapped_column(server_default=true())
    created_at: Mapped[CreatedAt]


class Department(Base):
    __tablename__ = "department"
    __table_args__ = (
        # Target of composite foreign keys, so a child row cannot point at another tenant.
        UniqueConstraint("organization_id", "id"),
        UniqueConstraint("organization_id", "name"),
    )

    id: Mapped[UuidPk]
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organization.id"))
    name: Mapped[str] = mapped_column(Text)
    created_at: Mapped[CreatedAt]
