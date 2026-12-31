import uuid
from enum import StrEnum

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    SmallInteger,
    Text,
    UniqueConstraint,
    func,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base, CreatedAt, UuidPk


class Role(StrEnum):
    EMPLOYEE = "employee"
    KNOWLEDGE_MANAGER = "knowledge_manager"
    ORG_ADMIN = "org_admin"


class User(Base):
    __tablename__ = "app_user"  # "user" is a reserved word in PostgreSQL
    __table_args__ = (
        UniqueConstraint("organization_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "department_id"],
            ["department.organization_id", "department.id"],
        ),
        CheckConstraint("clearance BETWEEN 0 AND 3", name="clearance"),
    )

    id: Mapped[UuidPk]
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organization.id"))
    department_id: Mapped[uuid.UUID]
    email: Mapped[str] = mapped_column(Text)
    password_hash: Mapped[str] = mapped_column(Text)
    full_name: Mapped[str] = mapped_column(Text)
    clearance: Mapped[int] = mapped_column(SmallInteger)
    is_active: Mapped[bool] = mapped_column(server_default=true())
    created_at: Mapped[CreatedAt]

    roles: Mapped[list["UserRole"]] = relationship(cascade="all, delete-orphan")


# Lan@x.vn and lan@x.vn are the same login.
Index("uq_app_user_email_lower", func.lower(User.email), unique=True)


class UserRole(Base):
    __tablename__ = "user_role"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "user_id"],
            ["app_user.organization_id", "app_user.id"],
        ),
        CheckConstraint("role IN ('employee', 'knowledge_manager', 'org_admin')", name="role"),
    )

    organization_id: Mapped[uuid.UUID]
    user_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    role: Mapped[str] = mapped_column(Text, primary_key=True)
    created_at: Mapped[CreatedAt]
