from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response, status

from app.core.config import Settings
from app.core.database import build_engine, is_database_ready
from app.modules.identity.router import router as identity_router
from app.modules.identity.service import load_auth_context
from app.modules.organization.router import router as organization_router


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    engine = build_engine(settings.database_url.get_secret_value())

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        engine.dispose()

    app = FastAPI(title="Enterprise AI Workspace", lifespan=lifespan)
    app.state.engine = engine
    app.state.settings = settings
    app.state.load_auth_context = load_auth_context
    app.include_router(identity_router, prefix="/api/v1")
    app.include_router(organization_router, prefix="/api/v1")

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
