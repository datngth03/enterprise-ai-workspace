from fastapi import APIRouter

from app.core.auth import CurrentUser
from app.core.database import SessionDep
from app.core.schemas import IdName, Page, PageLimit, PageOffset
from app.modules.organization import service

router = APIRouter(tags=["organization"])


@router.get("/departments")
def list_departments(
    context: CurrentUser,
    session: SessionDep,
    limit: PageLimit = 20,
    offset: PageOffset = 0,
) -> Page[IdName]:
    departments, total = service.list_departments(session, context, limit=limit, offset=offset)
    return Page(items=[IdName.model_validate(row) for row in departments], total=total)
