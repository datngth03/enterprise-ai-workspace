import logging
import time
import uuid

from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.exceptions import RequestTooLargeError, internal_error_response
from app.core.logging import request_id_var

logger = logging.getLogger(__name__)

MAX_BODY_BYTES = 1024 * 1024
MAX_UPLOAD_BODY_BYTES = 21 * 1024 * 1024  # a 20 MB file and the other form fields
MAX_DISCARDED_BYTES = 100 * 1024 * 1024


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
        finished: float | None = None
        status: int | None = None

        async def send_with_id(message: Message) -> None:
            nonlocal status, finished
            if message["type"] == "http.response.start":
                status = message["status"]
                MutableHeaders(scope=message)["X-Request-ID"] = request_id
            await send(message)
            if message["type"] == "http.response.body" and not message.get("more_body"):
                finished = time.perf_counter()  # background work after this is not the request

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
                "duration_ms": round(((finished or time.perf_counter()) - started) * 1000),
            }
            logger.info("Request finished", extra={"fields": fields})
            request_id_var.reset(token)


class BodyLimitMiddleware:
    """Stop reading a request body that is too large, before it fills the memory or the disk.

    FastAPI reads the whole form before it checks the token, so this protects against anyone.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        content_type = Headers(scope=scope).get("content-type", "")
        is_upload = content_type.startswith("multipart/form-data")
        limit = MAX_UPLOAD_BODY_BYTES if is_upload else MAX_BODY_BYTES
        size = 0

        async def limited_receive() -> Message:
            nonlocal size
            message = await receive()
            size += len(message.get("body", b""))
            if size > limit:
                # Closing while the client is still sending would lose our answer, so read on
                # for a while and throw the data away.
                while message.get("more_body") and size <= MAX_DISCARDED_BYTES:
                    message = await receive()
                    size += len(message.get("body", b""))
                raise RequestTooLargeError
            return message

        await self.app(scope, limited_receive, send)
