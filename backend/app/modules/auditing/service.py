import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.auth import AuthContext, Permission
from app.core.logging import request_id_var
from app.modules.auditing.models import AuditEvent, Outcome

LOGIN_ACTION = "auth.login"


def record_login(
    session: Session,
    *,
    email: str,
    user_id: uuid.UUID | None,
    organization_id: uuid.UUID | None,
    outcome: Outcome,
) -> None:
    """Add the event to the caller's transaction. The caller commits."""
    session.add(
        AuditEvent(
            organization_id=organization_id,
            # Without the right password we know which account was tried, not who tried it.
            actor_user_id=user_id if outcome == Outcome.SUCCESS else None,
            action=LOGIN_ACTION,
            resource_type="user",
            resource_id=user_id,
            outcome=outcome,
            request_id=request_id_var.get(),
            detail={"email": email},
        )
    )


def record(
    session: Session,
    context: AuthContext,
    *,
    action: str,
    outcome: Outcome,
    resource_type: str | None = None,
    resource_id: uuid.UUID | None = None,
    detail: dict[str, Any] | None = None,
) -> None:
    """Add an event about a logged-in user to the caller's transaction. The caller commits."""
    session.add(
        AuditEvent(
            organization_id=context.organization_id,
            actor_user_id=context.user_id,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            outcome=outcome,
            request_id=request_id_var.get(),
            detail=detail or {},
        )
    )


def record_permission_denied(
    session: Session, context: AuthContext, permission: Permission
) -> None:
    """Commits, because the refused request does nothing else."""
    record(session, context, action=permission, outcome=Outcome.DENIED)
    session.commit()


def count_failed_logins(session: Session, email: str, within: timedelta) -> int:
    query = select(func.count()).where(
        AuditEvent.action == LOGIN_ACTION,
        AuditEvent.outcome == Outcome.FAILURE,
        AuditEvent.created_at > func.now() - within,
        AuditEvent.detail["email"].astext == email,
    )
    return session.scalar(query) or 0


def list_events(
    session: Session,
    context: AuthContext,
    *,
    action: str | None,
    actor_user_id: uuid.UUID | None,
    since: datetime | None,
    until: datetime | None,
    limit: int,
    offset: int,
) -> tuple[list[AuditEvent], int]:
    conditions = [AuditEvent.organization_id == context.organization_id]
    if action:
        conditions.append(AuditEvent.action == action)
    if actor_user_id:
        conditions.append(AuditEvent.actor_user_id == actor_user_id)
    if since:
        conditions.append(AuditEvent.created_at >= since)
    if until:
        conditions.append(AuditEvent.created_at < until)

    page = select(AuditEvent).where(*conditions).order_by(AuditEvent.id.desc())
    total = session.scalar(select(func.count()).select_from(AuditEvent).where(*conditions)) or 0
    return list(session.scalars(page.limit(limit).offset(offset))), total
