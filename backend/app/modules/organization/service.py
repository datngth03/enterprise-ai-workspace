import uuid

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.core.auth import AuthContext
from app.modules.organization.models import Department, Organization


def active_organization_ids() -> Select[tuple[uuid.UUID]]:
    """Subquery for other modules, so they do not touch the organization table themselves."""
    return select(Organization.id).where(Organization.is_active)


def get_organization(session: Session, context: AuthContext) -> Organization:
    return session.get_one(Organization, context.organization_id)


def get_own_department(session: Session, context: AuthContext) -> Department:
    return session.get_one(Department, context.department_id)


def list_departments(
    session: Session, context: AuthContext, *, limit: int, offset: int
) -> tuple[list[Department], int]:
    own = Department.organization_id == context.organization_id
    page = select(Department).where(own).order_by(Department.name).limit(limit).offset(offset)
    total = session.scalar(select(func.count()).select_from(Department).where(own)) or 0
    return list(session.scalars(page)), total
