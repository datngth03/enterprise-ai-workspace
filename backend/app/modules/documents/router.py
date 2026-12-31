import uuid
from collections.abc import Iterator
from typing import Annotated, BinaryIO
from urllib.parse import quote

from fastapi import APIRouter, Depends, Form, Request, UploadFile, status
from fastapi.responses import StreamingResponse

from app.core.auth import AuthContext, Permission, require
from app.core.database import SessionDep
from app.core.schemas import Page, PageLimit, PageOffset
from app.core.security import AccessLevel
from app.modules.documents import service
from app.modules.documents.models import DocumentStatus
from app.modules.documents.schemas import DocumentOut, DocumentUpdate, Title, VersionOut
from app.modules.documents.service import CurrentDocument
from app.modules.documents.storage import CHUNK_BYTES, FileStorage

router = APIRouter(prefix="/documents", tags=["documents"])

Reader = Annotated[AuthContext, Depends(require(Permission.DOCUMENT_READ))]
Uploader = Annotated[AuthContext, Depends(require(Permission.DOCUMENT_UPLOAD))]
Manager = Annotated[AuthContext, Depends(require(Permission.DOCUMENT_MANAGE))]


def get_storage(request: Request) -> FileStorage:
    return request.app.state.storage


StorageDep = Annotated[FileStorage, Depends(get_storage)]


@router.post("", status_code=status.HTTP_202_ACCEPTED)
def upload_document(
    context: Uploader,
    session: SessionDep,
    storage: StorageDep,
    file: UploadFile,
    title: Annotated[Title, Form()],
    classification: Annotated[AccessLevel, Form()],
    department_id: Annotated[uuid.UUID | None, Form()] = None,
) -> DocumentOut:
    """PDF or DOCX, at most 20 MB. Leave department_id out to share with the whole company."""
    current = service.upload_document(
        session,
        storage,
        context,
        file=file.file,
        file_name=file.filename or "",
        title=title,
        department_id=department_id,
        classification=classification,
    )
    return _to_response(current)


@router.get("")
def list_documents(
    context: Reader,
    session: SessionDep,
    status: DocumentStatus | None = None,
    department_id: uuid.UUID | None = None,
    limit: PageLimit = 20,
    offset: PageOffset = 0,
) -> Page[DocumentOut]:
    """Newest first, only the documents the caller may read."""
    documents, total = service.list_documents(
        session, context, status=status, department_id=department_id, limit=limit, offset=offset
    )
    return Page(items=[_to_response(current) for current in documents], total=total)


@router.get("/{document_id}")
def get_document(context: Reader, session: SessionDep, document_id: uuid.UUID) -> DocumentOut:
    return _to_response(service.get_document(session, context, document_id))


@router.get("/{document_id}/file", response_class=StreamingResponse)
def download_file(
    context: Reader, session: SessionDep, storage: StorageDep, document_id: uuid.UUID
) -> StreamingResponse:
    version, file = service.open_file(session, storage, context, document_id)
    return StreamingResponse(
        _read_in_chunks(file),
        media_type=version.mime_type,
        headers={
            # "attachment" makes the browser save the file instead of opening it on our site.
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(version.file_name)}",
            "Content-Length": str(version.size_bytes),
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


@router.patch("/{document_id}")
def update_document(
    context: Manager, session: SessionDep, document_id: uuid.UUID, body: DocumentUpdate
) -> DocumentOut:
    changes = body.model_dump(exclude_unset=True)
    return _to_response(service.update_document(session, context, document_id, changes))


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_document(context: Manager, session: SessionDep, document_id: uuid.UUID) -> None:
    service.delete_document(session, context, document_id)


def _read_in_chunks(file: BinaryIO) -> Iterator[bytes]:
    with file:
        while chunk := file.read(CHUNK_BYTES):
            yield chunk


def _to_response(current: CurrentDocument) -> DocumentOut:
    document, version = current
    return DocumentOut(
        id=document.id,
        title=document.title,
        department_id=document.department_id,
        classification=AccessLevel(document.classification),
        created_by=document.created_by,
        created_at=document.created_at,
        current_version=VersionOut.model_validate(version),
    )
