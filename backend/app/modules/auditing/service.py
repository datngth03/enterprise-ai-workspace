import uuid
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.modules.auditing.models import AuditEvent, Outcome

LOGIN_ACTION = "auth.login"


def record_login(
    session: Session,
    *,
    email: str,
    user_id: uuid.UUID | None,
    organization_id: uuid.UUID | None,
    succeeded: bool,
) -> None:
    """Add the event to the caller's transaction. The caller commits."""
    session.add(
        AuditEvent(
            organization_id=organization_id,
            # After a wrong password we know which account was tried, not who tried it.
            actor_user_id=user_id if succeeded else None,
            action=LOGIN_ACTION,
            resource_type="user",
            resource_id=user_id,
            outcome=Outcome.SUCCESS if succeeded else Outcome.FAILURE,
            detail={"email": email},
        )
    )


def count_failed_logins(session: Session, email: str, within: timedelta) -> int:
    query = select(func.count()).where(
        AuditEvent.action == LOGIN_ACTION,
        AuditEvent.outcome == Outcome.FAILURE,
        AuditEvent.created_at > func.now() - within,
        AuditEvent.detail["email"].astext == email,
    )
    return session.scalar(query) or 0
