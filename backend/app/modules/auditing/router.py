import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import AwareDatetime

from app.core.auth import AuthContext, Permission, require
from app.core.database import SessionDep
from app.core.schemas import Page, PageLimit, PageOffset
from app.modules.auditing import service
from app.modules.auditing.schemas import AuditEventOut

router = APIRouter(tags=["auditing"])


@router.get("/audit-events")
def list_audit_events(
    context: Annotated[AuthContext, Depends(require(Permission.AUDIT_READ))],
    session: SessionDep,
    action: Annotated[str | None, Query(max_length=100, pattern=r"^[a-z_.]+$")] = None,
    actor_user_id: uuid.UUID | None = None,
    since: AwareDatetime | None = None,
    until: AwareDatetime | None = None,
    limit: PageLimit = 20,
    offset: PageOffset = 0,
) -> Page[AuditEventOut]:
    """Newest first, the caller's company only."""
    events, total = service.list_events(
        session,
        context,
        action=action,
        actor_user_id=actor_user_id,
        since=since,
        until=until,
        limit=limit,
        offset=offset,
    )
    return Page(items=[AuditEventOut.model_validate(event) for event in events], total=total)
