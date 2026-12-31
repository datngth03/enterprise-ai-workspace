import json
import logging
import sys
from contextvars import ContextVar
from datetime import UTC, datetime

# A context variable has its own value per request, even when requests run at the same time.
request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)


class JsonFormatter(logging.Formatter):
    """One JSON object per line. Extra fields go in extra={"fields": {...}}."""

    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": request_id_var.get(),
        } | getattr(record, "fields", {})
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, default=str)


class _JsonHandler(logging.StreamHandler):
    pass


def configure_logging() -> None:
    handler = _JsonHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers = [old for old in root.handlers if not isinstance(old, _JsonHandler)] + [handler]
    root.setLevel(logging.INFO)

    # Uvicorn installs its own plain-text handlers; send its messages through ours instead.
    server = logging.getLogger("uvicorn")
    server.handlers.clear()
    server.propagate = True
    # RequestMiddleware logs every request with its ID and duration.
    logging.getLogger("uvicorn.access").disabled = True
