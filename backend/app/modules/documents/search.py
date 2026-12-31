import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.auth import AuthContext
from app.core.security import AccessLevel
from app.modules.documents.access import readable_documents
from app.modules.documents.models import (
    Document,
    DocumentChunk,
    DocumentStatus,
    DocumentVersion,
)


@dataclass(frozen=True)
class FoundChunk:
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    title: str
    file_name: str
    heading: str | None
    page_from: int | None
    page_to: int | None
    content: str
    score: float  # 1 is the same direction as the question, 0 is unrelated


def search_chunks(
    session: Session,
    context: AuthContext,
    *,
    vector: list[float],
    embedding_model: str,
    limit: int,
) -> list[FoundChunk]:
    """The nearest chunks among those the user may read, best first.

    The access rule is part of the query. Filtering afterwards would return too few results, and
    the gaps would tell the user that hidden documents about this subject exist.
    """
    distance = DocumentChunk.embedding.cosine_distance(vector)
    rows = session.execute(
        select(
            DocumentChunk.id,
            Document.id,
            Document.title,
            DocumentVersion.file_name,
            DocumentChunk.heading,
            DocumentChunk.page_from,
            DocumentChunk.page_to,
            DocumentChunk.content,
            1 - distance,
        )
        .join(DocumentVersion, DocumentVersion.id == DocumentChunk.document_version_id)
        .join(Document, Document.id == DocumentVersion.document_id)
        .where(
            readable_documents(context),
            DocumentChunk.organization_id == context.organization_id,
            # A document can become restricted after its chunks were made.
            Document.classification < AccessLevel.RESTRICTED,
            DocumentVersion.is_current,
            DocumentVersion.status == DocumentStatus.READY,
            DocumentChunk.embedding_model == embedding_model,
        )
        .order_by(distance, DocumentChunk.id)
        .limit(limit)
    )
    return [FoundChunk(*row) for row in rows]
