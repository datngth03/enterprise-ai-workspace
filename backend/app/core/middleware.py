import logging
import time
import uuid

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.exceptions import internal_error_response
from app.core.logging import request_id_var

logger = logging.getLogger(__name__)


class RequestMiddleware:
    """Give every request an ID, log it once, and turn unexpected exceptions into a plain 500."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        # Always made here: an ID chosen by the client could imitate someone else's request.
        request_id = uuid.uuid4().hex
        token = request_id_var.set(request_id)
        started = time.perf_counter()
        status: int | None = None

        async def send_with_id(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                MutableHeaders(scope=message)["X-Request-ID"] = request_id
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        except Exception:
            logger.exception("Unhandled exception")
            if status is not None:
                raise  # part of the response is already sent, so it cannot become a 500
            await internal_error_response()(scope, receive, send_with_id)
        finally:
            fields = {
                "method": scope["method"],
                "path": scope["path"],  # without the query string, which may hold search terms
                "status": status,
                "duration_ms": round((time.perf_counter() - started) * 1000),
            }
            logger.info("Request finished", extra={"fields": fields})
            request_id_var.reset(token)
