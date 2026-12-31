from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

from anyio import CapacityLimiter
from fastapi import FastAPI, Request, Response, status
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.database import build_engine, is_database_ready
from app.core.exceptions import ErrorResponse, register_error_handlers
from app.core.logging import configure_logging
from app.core.middleware import BodyLimitMiddleware, RequestMiddleware
from app.modules.ai_gateway.service import (
    AiGateway,
    build_embedding_provider,
    build_llm_provider,
)
from app.modules.auditing.router import router as auditing_router
from app.modules.auditing.service import record_permission_denied
from app.modules.documents.router import router as documents_router
from app.modules.documents.storage import LocalFileStorage
from app.modules.identity.router import router as identity_router
from app.modules.identity.service import load_auth_context
from app.modules.organization.router import router as organization_router
from app.modules.rag.router import router as rag_router


def create_app(
    settings: Settings | None = None, open_session: Callable[[], Session] | None = None
) -> FastAPI:
    """Uvicorn passes nothing. Tests pass their own settings and database session."""
    configure_logging()
    settings = settings or Settings()
    engine = build_engine(settings.database_url.get_secret_value())
    open_session = open_session or (lambda: Session(engine))

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        engine.dispose()

    app = FastAPI(title="Enterprise AI Workspace", lifespan=lifespan)
    app.state.engine = engine
    app.state.open_session = open_session
    app.state.ai_gateway = AiGateway(
        open_session, build_embedding_provider(settings), build_llm_provider(settings)
    )
    app.state.settings = settings
    app.state.storage = LocalFileStorage(settings.storage_dir)
    # One document at a time: PDFium is not thread-safe, and the API needs the CPU as well.
    app.state.processing_limiter = CapacityLimiter(1)
    app.state.load_auth_context = load_auth_context
    app.state.record_permission_denied = record_permission_denied
    app.add_middleware(BodyLimitMiddleware)
    app.add_middleware(RequestMiddleware)  # added last, so it is the outermost
    register_error_handlers(app)
    for router in (
        identity_router,
        organization_router,
        auditing_router,
        documents_router,
        rag_router,
    ):
        app.include_router(
            router, prefix="/api/v1", responses={"default": {"model": ErrorResponse}}
        )

    @app.get("/health/live", tags=["health"])
    def live() -> dict[str, str]:
        """The process is running. Does not touch the database."""
        return {"status": "ok"}

    @app.get("/health/ready", tags=["health"])
    def ready(request: Request, response: Response) -> dict[str, str]:
        """The app can serve requests, so its database must answer."""
        if is_database_ready(request.app.state.engine):
            return {"status": "ok"}
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {"status": "database_unavailable"}

    return app
