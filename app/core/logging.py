"""Structured JSON logging with a request-scoped correlation id."""

from __future__ import annotations

import json
import logging
import sys
import uuid
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

request_id_ctx: ContextVar[str] = ContextVar("request_id", default="-")
user_id_ctx: ContextVar[str] = ContextVar("user_id", default="-")
job_id_ctx: ContextVar[str] = ContextVar("job_id", default="-")

SENSITIVE_KEYS = {
    "authorization",
    "api_key",
    "ninerouter_api_key",
    "password",
    "password_hash",
    "access_token",
    "content",
    "file_content",
    "raw_data",
}

#: Promoted to top-level LogRecord attributes so the formatter emits them directly.
_RESERVED_EVENT_FIELDS = {
    "request_id",
    "user_id",
    "job_id",
    "duration_ms",
    "status_code",
    "method",
    "path",
    "error_code",
}


def new_request_id() -> str:
    return uuid.uuid4().hex


class JsonFormatter(logging.Formatter):
    """Emit one JSON object per log record."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "event": getattr(record, "event", record.getMessage()),
            "message": record.getMessage(),
            "request_id": getattr(record, "request_id", request_id_ctx.get()),
            "user_id": getattr(record, "user_id", user_id_ctx.get()),
            "job_id": getattr(record, "job_id", job_id_ctx.get()),
        }
        for key in ("duration_ms", "status_code", "method", "path", "error_code"):
            value = getattr(record, key, None)
            if value is not None:
                payload[key] = value
        extra = getattr(record, "extra_fields", None)
        if isinstance(extra, dict):
            for key, value in extra.items():
                if key.lower() in SENSITIVE_KEYS:
                    continue
                payload[key] = value
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str, ensure_ascii=False)


def configure_logging(level: str = "INFO") -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level.upper())
    for noisy in ("uvicorn.access", "httpx", "httpcore"):
        logging.getLogger(noisy).setLevel("WARNING")


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)


def log_event(logger: logging.Logger, event: str, level: int = logging.INFO, **fields: Any) -> None:
    """Log a structured event; sensitive keys are dropped by the formatter."""
    extra: dict[str, Any] = {"event": event}
    leftovers: dict[str, Any] = {}
    for key, value in fields.items():
        if key in _RESERVED_EVENT_FIELDS:
            extra[key] = value
        else:
            leftovers[key] = value
    if leftovers:
        extra["extra_fields"] = leftovers
    logger.log(level, event, extra=extra)
