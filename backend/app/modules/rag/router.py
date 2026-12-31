from typing import Annotated

from fastapi import APIRouter, Depends, Request

from app.core.auth import AuthContext, Permission, require
from app.core.database import SessionDep
from app.modules.ai_gateway.service import AiGateway
from app.modules.rag import service
from app.modules.rag.schemas import SearchRequest, SearchResponse, SearchResult

router = APIRouter(prefix="/knowledge", tags=["knowledge"])

Asker = Annotated[AuthContext, Depends(require(Permission.KNOWLEDGE_ASK))]


def get_gateway(request: Request) -> AiGateway:
    return request.app.state.ai_gateway


GatewayDep = Annotated[AiGateway, Depends(get_gateway)]


@router.post("/search")
def search(
    context: Asker, session: SessionDep, gateway: GatewayDep, body: SearchRequest
) -> SearchResponse:
    """The passages closest to the query, only from documents the caller may read."""
    chunks = service.search(session, gateway, context, body.query, body.limit)
    return SearchResponse(items=[SearchResult.model_validate(chunk) for chunk in chunks])
