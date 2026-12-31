import uuid
from collections.abc import Callable, Iterator
from typing import Annotated, BinaryIO
from urllib.parse import quote

from anyio import to_thread
from fastapi import APIRouter, BackgroundTasks, Depends, Form, Request, UploadFile, status
from fastapi.responses import StreamingResponse

from app.core.auth import AuthContext, Permission, require
from app.core.database import SessionDep
from app.core.schemas import Page, PageLimit, PageOffset
from app.core.security import AccessLevel
from app.modules.documents import service
from app.modules.documents.models import DocumentStatus
from app.modules.documents.processing import process_version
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


def get_processor(
    request: Request, background_tasks: BackgroundTasks
) -> Callable[[CurrentDocument], None]:
    """Return a function that has a waiting document processed once the response is sent."""
    state = request.app.state

    async def run(version_id: uuid.UUID) -> None:
        # Waiting for the limiter here takes no thread. A plain background function would take one
        # for each waiting document, and with 40 of them the API could not answer anyone.
        await to_thread.run_sync(
            process_version,
            state.open_session,
            state.storage,
            state.ai_gateway,
            version_id,
            limiter=state.processing_limiter,
        )

    def process_if_waiting(current: CurrentDocument) -> None:
        if current.version.status == DocumentStatus.UPLOADED:
            background_tasks.add_task(run, current.version.id)

    return process_if_waiting


ProcessorDep = Annotated[Callable[[CurrentDocument], None], Depends(get_processor)]


@router.post("", status_code=status.HTTP_202_ACCEPTED)
def upload_document(
    context: Uploader,
    session: SessionDep,
    storage: StorageDep,
    process_if_waiting: ProcessorDep,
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
    process_if_waiting(current)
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
    context: Manager,
    session: SessionDep,
    process_if_waiting: ProcessorDep,
    document_id: uuid.UUID,
    body: DocumentUpdate,
) -> DocumentOut:
    changes = body.model_dump(exclude_unset=True)
    current = service.update_document(session, context, document_id, changes)
    process_if_waiting(current)
    return _to_response(current)


@router.post("/{document_id}/reprocess", status_code=status.HTTP_202_ACCEPTED)
def reprocess_document(
    request: Request,
    context: Manager,
    session: SessionDep,
    process_if_waiting: ProcessorDep,
    document_id: uuid.UUID,
) -> DocumentOut:
    """Only for a document that failed, is stuck for more than 10 minutes, or was made searchable
    with another embedding model than the one in use now."""
    model = request.app.state.ai_gateway.embedding_model
    current = service.reprocess_document(session, context, document_id, model)
    process_if_waiting(current)
    return _to_response(current)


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
