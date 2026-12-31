"""Turn an uploaded file into searchable chunks. Runs after the response, in the background."""

import logging
import time
import uuid
from collections.abc import Callable
from datetime import datetime
from typing import Any, NamedTuple

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.core.security import AccessLevel
from app.modules.ai_gateway.contracts import ProviderError
from app.modules.ai_gateway.service import AiGateway, Caller, Purpose
from app.modules.documents.chunking import Chunk, split_into_chunks
from app.modules.documents.extraction import ExtractionError, extract_text
from app.modules.documents.models import (
    Document,
    DocumentChunk,
    DocumentStatus,
    DocumentVersion,
)
from app.modules.documents.storage import FileStorage

logger = logging.getLogger(__name__)


class _Job(NamedTuple):
    version_id: uuid.UUID
    organization_id: uuid.UUID
    document_id: uuid.UUID
    storage_key: str
    mime_type: str
    started_at: datetime


def process_version(
    open_session: Callable[[], Session],
    storage: FileStorage,
    gateway: AiGateway,
    version_id: uuid.UUID,
) -> None:
    """Safe to call twice for the same version: only one call gets the job."""
    with open_session() as session:
        job = _claim(session, version_id)
        session.commit()
    if job is None:
        return

    # No database connection is held while the file is being read or the AI provider is working.
    started = time.perf_counter()
    fields: dict[str, Any] = {"document_version_id": version_id}
    try:
        with storage.open(job.storage_key) as file:
            extracted = extract_text(file, job.mime_type)
        # Read now, not at the start: the document may have become restricted in the meantime.
        with open_session() as session:
            document = session.get_one(Document, job.document_id)
        if document.classification == AccessLevel.RESTRICTED:
            chunks = []  # restricted text never leaves for an AI provider and is never searched
        else:
            chunks = split_into_chunks(extracted.lines)
        vectors = gateway.embed(
            [_text_to_embed(document.title, chunk) for chunk in chunks],
            "document",
            purpose=Purpose.INDEX_DOCUMENT,
            caller=Caller(document.organization_id, document.created_by),
        )
        rows = [
            DocumentChunk(
                organization_id=job.organization_id,
                document_version_id=job.version_id,
                ordinal=ordinal,
                page_from=chunk.page_from,
                page_to=chunk.page_to,
                heading=chunk.heading,
                content=chunk.content,
                embedding=vector,
                embedding_model=gateway.embedding_model,
            )
            for ordinal, (chunk, vector) in enumerate(zip(chunks, vectors, strict=True), start=1)
        ]
        with open_session() as session:
            fields["chunks"] = _save(session, job, extracted.page_count, rows)
            session.commit()
        error_code = None
    except (ExtractionError, ProviderError) as error:
        error_code = error.code
    except Exception:
        logger.exception("Document processing crashed", extra={"fields": fields})
        error_code = "processing_failed"

    if error_code:
        with open_session() as session:
            _finish(session, job, status=DocumentStatus.FAILED, error_code=error_code)
            session.commit()
    fields |= {
        "error_code": error_code,
        "duration_ms": round((time.perf_counter() - started) * 1000),
    }
    logger.info("Document processed", extra={"fields": fields})


def _text_to_embed(title: str, chunk: Chunk) -> str:
    # "Điều 12" alone says nothing about annual leave. The titles above it do.
    return "\n".join(part for part in (title, chunk.heading, chunk.content) if part)


def _claim(session: Session, version_id: uuid.UUID) -> _Job | None:
    """One atomic UPDATE, so two runs can never both take the same version."""
    row = session.execute(
        update(DocumentVersion)
        .where(DocumentVersion.id == version_id, DocumentVersion.status == DocumentStatus.UPLOADED)
        .values(
            status=DocumentStatus.PROCESSING,
            error_code=None,
            processing_started_at=func.clock_timestamp(),
        )
        .returning(
            DocumentVersion.id,
            DocumentVersion.organization_id,
            DocumentVersion.document_id,
            DocumentVersion.storage_key,
            DocumentVersion.mime_type,
            DocumentVersion.processing_started_at,
        )
    ).one_or_none()
    return _Job(*row) if row else None


def _save(
    session: Session, job: _Job, page_count: int | None, rows: list[DocumentChunk]
) -> int | None:
    """Replace the chunks and mark the version ready together. Returns how many were saved."""
    if not _finish(session, job, status=DocumentStatus.READY, page_count=page_count):
        return None
    session.execute(
        delete(DocumentChunk).where(DocumentChunk.document_version_id == job.version_id)
    )
    classification = session.scalar(
        select(Document.classification).where(Document.id == job.document_id)
    )
    if classification == AccessLevel.RESTRICTED:
        return 0  # it became restricted while the vectors were being made
    session.add_all(rows)
    return len(rows)


def _finish(session: Session, job: _Job, **values: Any) -> bool:
    """False if someone restarted the version in the meantime. That later run counts, not this."""
    result = session.execute(
        update(DocumentVersion)
        .where(
            DocumentVersion.id == job.version_id,
            DocumentVersion.status == DocumentStatus.PROCESSING,
            DocumentVersion.processing_started_at == job.started_at,
        )
        .values(**values)
    )
    return result.rowcount == 1
