from typing import Annotated

from fastapi import APIRouter, Query

from app.core.auth import CurrentUser
from app.core.database import SessionDep
from app.core.schemas import IdName, Page
from app.modules.organization import service

router = APIRouter(tags=["organization"])


@router.get("/departments")
def list_departments(
    context: CurrentUser,
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[IdName]:
    departments, total = service.list_departments(session, context, limit=limit, offset=offset)
    return Page(items=[IdName.model_validate(row) for row in departments], total=total)
