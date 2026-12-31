import unicodedata
import uuid
from datetime import timedelta
from typing import Any, BinaryIO, NamedTuple

from sqlalchemy import and_, exists, func, or_, select, update
from sqlalchemy.orm import Session

from app.core.auth import AuthContext, Permission
from app.core.exceptions import AppError
from app.core.security import AccessLevel
from app.modules.auditing import service as auditing
from app.modules.auditing.service import Outcome
from app.modules.documents.access import readable_documents
from app.modules.documents.file_check import detect_mime_type
from app.modules.documents.models import (
    Document,
    DocumentChunk,
    DocumentStatus,
    DocumentVersion,
)
from app.modules.documents.search import FoundChunk, search_chunks
from app.modules.documents.storage import FileStorage

__all__ = ["FoundChunk", "search_chunks"]  # defined in search.py, offered to other modules here


class DocumentNotFoundError(AppError):
    """Also raised when the document exists but the user may not know that."""

    status_code = 404
    code = "document_not_found"
    message = "Document not found"


class ClassificationAboveClearanceError(AppError):
    status_code = 403
    code = "classification_above_clearance"
    message = "The classification cannot be higher than your own clearance"


class DepartmentNotAllowedError(AppError):
    status_code = 403
    code = "department_not_allowed"
    message = "Choose your own department, or none for the whole company"


class DocumentNotReprocessableError(AppError):
    status_code = 409
    code = "document_not_reprocessable"
    message = "Only a document that failed or got stuck can be processed again"


class CurrentDocument(NamedTuple):
    document: Document
    version: DocumentVersion


STUCK_AFTER = timedelta(minutes=10)

_current_version = and_(DocumentVersion.document_id == Document.id, DocumentVersion.is_current)


def upload_document(
    session: Session,
    storage: FileStorage,
    context: AuthContext,
    *,
    file: BinaryIO,
    file_name: str,
    title: str,
    department_id: uuid.UUID | None,
    classification: AccessLevel,
) -> CurrentDocument:
    _check_department(context, department_id)
    _check_classification(context, classification)
    file_name = _clean_file_name(file_name)
    mime_type = detect_mime_type(file, file_name)

    stored = storage.save(file)
    try:
        document = Document(
            organization_id=context.organization_id,
            department_id=department_id,
            title=title,
            classification=classification,
            created_by=context.user_id,
        )
        session.add(document)
        session.flush()
        version = DocumentVersion(
            organization_id=context.organization_id,
            document_id=document.id,
            version_no=1,
            is_current=True,
            file_name=file_name,
            mime_type=mime_type,
            size_bytes=stored.size_bytes,
            sha256=stored.sha256,
            storage_key=stored.key,
            status=DocumentStatus.UPLOADED,
        )
        session.add(version)
        _audit(session, context, Permission.DOCUMENT_UPLOAD, document.id)
        session.commit()
    except BaseException:
        # A database rollback does not remove files, so do it here.
        storage.delete(stored.key)
        raise
    return CurrentDocument(document, version)


def list_documents(
    session: Session,
    context: AuthContext,
    *,
    status: DocumentStatus | None,
    department_id: uuid.UUID | None,
    limit: int,
    offset: int,
) -> tuple[list[CurrentDocument], int]:
    conditions = [readable_documents(context)]
    if status:
        conditions.append(DocumentVersion.status == status)
    if department_id:
        conditions.append(Document.department_id == department_id)

    matching = (
        select(Document, DocumentVersion).join(DocumentVersion, _current_version).where(*conditions)
    )
    page = matching.order_by(Document.created_at.desc(), Document.id).limit(limit).offset(offset)
    total = session.scalar(select(func.count()).select_from(matching.subquery())) or 0
    return [CurrentDocument(*row) for row in session.execute(page)], total


def get_document(
    session: Session,
    context: AuthContext,
    document_id: uuid.UUID,
    action: str = Permission.DOCUMENT_READ,
) -> CurrentDocument:
    """Return a document the user may read. `action` names the attempt in the audit log."""
    row = session.execute(
        select(Document, DocumentVersion)
        .join(DocumentVersion, _current_version)
        .where(Document.id == document_id, readable_documents(context))
    ).one_or_none()
    if row:
        return CurrentDocument(*row)

    # The user gets the same 404 either way. The audit log keeps the difference, but only for
    # the user's own company. Both cases write one row, so they also take the same time.
    is_hidden = session.scalar(
        select(
            exists().where(
                Document.id == document_id,
                Document.organization_id == context.organization_id,
                Document.deleted_at.is_(None),
            )
        )
    )
    _audit(session, context, action, document_id, Outcome.DENIED if is_hidden else Outcome.FAILURE)
    session.commit()
    raise DocumentNotFoundError


def open_file(
    session: Session, storage: FileStorage, context: AuthContext, document_id: uuid.UUID
) -> tuple[DocumentVersion, BinaryIO]:
    action = "document.download"
    _, version = get_document(session, context, document_id, action)
    file = storage.open(version.storage_key)
    _audit(session, context, action, document_id)
    session.commit()
    return version, file


def update_document(
    session: Session, context: AuthContext, document_id: uuid.UUID, changes: dict[str, Any]
) -> CurrentDocument:
    """Apply only the given fields: title, department_id, classification."""
    action = "document.update"
    current = get_document(session, context, document_id, action)
    if "department_id" in changes:
        _check_department(context, changes["department_id"])
    if "classification" in changes:
        _check_classification(context, changes["classification"])
    document = current.document
    old_title = document.title
    was_restricted = document.classification == AccessLevel.RESTRICTED
    for name, value in changes.items():
        setattr(document, name, value)
    # The title is part of every vector, and a restricted document has no chunks at all.
    needs_new_vectors = was_restricted or document.title != old_title
    if needs_new_vectors and document.classification != AccessLevel.RESTRICTED:
        session.execute(
            update(DocumentVersion)
            .where(
                DocumentVersion.id == current.version.id,
                DocumentVersion.status != DocumentStatus.FAILED,
            )
            .values(status=DocumentStatus.UPLOADED)
        )
    # Names only: an admin may read the audit log without being allowed to see the document.
    _audit(session, context, action, document_id, detail={"changed": sorted(changes)})
    session.commit()
    return current


def reprocess_document(
    session: Session, context: AuthContext, document_id: uuid.UUID, embedding_model: str
) -> CurrentDocument:
    """Put a document back in line: it failed, its processing died with the server, or its vectors
    come from another model than the one in use."""
    action = "document.reprocess"
    current = get_document(session, context, document_id, action)
    last_sign_of_life = func.coalesce(
        DocumentVersion.processing_started_at, DocumentVersion.created_at
    )
    result = session.execute(
        update(DocumentVersion)
        .where(
            DocumentVersion.id == current.version.id,
            or_(
                DocumentVersion.status == DocumentStatus.FAILED,
                and_(
                    DocumentVersion.status == DocumentStatus.READY,
                    exists().where(
                        DocumentChunk.document_version_id == DocumentVersion.id,
                        DocumentChunk.embedding_model != embedding_model,
                    ),
                ),
                and_(
                    DocumentVersion.status != DocumentStatus.READY,
                    last_sign_of_life < func.now() - STUCK_AFTER,
                ),
            ),
        )
        .values(status=DocumentStatus.UPLOADED, error_code=None)
    )
    if not result.rowcount:
        raise DocumentNotReprocessableError
    _audit(session, context, action, document_id)
    session.commit()
    return current


def delete_document(session: Session, context: AuthContext, document_id: uuid.UUID) -> None:
    """Hide the document everywhere at once. The file and the rows stay."""
    action = "document.delete"
    current = get_document(session, context, document_id, action)
    current.document.deleted_at = func.now()
    _audit(session, context, action, document_id)
    session.commit()


def _check_department(context: AuthContext, department_id: uuid.UUID | None) -> None:
    if department_id not in (None, context.department_id):
        raise DepartmentNotAllowedError


def _check_classification(context: AuthContext, classification: AccessLevel) -> None:
    if classification > context.clearance:
        raise ClassificationAboveClearanceError


def _clean_file_name(name: str) -> str:
    """Drop any folder, invisible characters and excess length. The extension stays."""
    name = unicodedata.normalize("NFC", name).replace("\\", "/").rsplit("/", 1)[-1]
    return "".join(char for char in name if char.isprintable()).strip()[-255:]


def _audit(
    session: Session,
    context: AuthContext,
    action: str,
    document_id: uuid.UUID,
    outcome: Outcome = Outcome.SUCCESS,
    detail: dict[str, Any] | None = None,
) -> None:
    auditing.record(
        session,
        context,
        action=action,
        outcome=outcome,
        resource_type="document",
        resource_id=document_id,
        detail=detail,
    )
