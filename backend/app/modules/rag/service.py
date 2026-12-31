from sqlalchemy.orm import Session

from app.core.auth import AuthContext
from app.modules.ai_gateway.service import AiGateway, Caller, Purpose
from app.modules.auditing import service as auditing
from app.modules.auditing.service import Outcome
from app.modules.documents import service as documents
from app.modules.documents.service import FoundChunk


def search(
    session: Session, gateway: AiGateway, context: AuthContext, query: str, limit: int
) -> list[FoundChunk]:
    # Checking the token used the session. Committing gives its connection back to the pool while
    # the provider works, which can take seconds.
    session.commit()
    (vector,) = gateway.embed(
        [query],
        "query",
        purpose=Purpose.SEARCH,
        caller=Caller(context.organization_id, context.user_id),
    )
    chunks = documents.search_chunks(
        session,
        context,
        vector=vector,
        embedding_model=gateway.embedding_model,
        limit=limit,
    )
    # Without the query: people search for private things, and admins can read the audit log.
    auditing.record(
        session,
        context,
        action="knowledge.search",
        outcome=Outcome.SUCCESS,
        detail={"results": len(chunks)},
    )
    session.commit()
    return chunks
