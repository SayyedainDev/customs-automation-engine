"""Structured JSON logging with request-ID propagation and secret redaction."""

from __future__ import annotations

from contextvars import ContextVar
from datetime import datetime, timezone
import json
import logging
import re

request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)

_GROQ_KEY_RE = re.compile(r"\bgsk_[A-Za-z0-9_-]+\b")
_BEARER_RE = re.compile(r"\bBearer\s+[A-Za-z0-9._~+/=-]+\b", re.IGNORECASE)
_DSN_CRED_RE = re.compile(
    r"(postgres(?:ql)?(?:\+psycopg)?://[^:@\s/]+:)([^@\s]+)(@)",
    re.IGNORECASE,
)
_KV_SECRET_RE = re.compile(
    r"((?:password|secret|api_key|token)\s*[=:]\s*)([^\s,;'\"]+)",
    re.IGNORECASE,
)

_SAFE_EXTRA_FIELDS = ("method", "path", "status_code", "duration_ms")


def redact_sensitive_text(message: str) -> str:
    """Scrub API keys, bearer tokens, and database credentials from log strings."""
    cleaned = _GROQ_KEY_RE.sub("gsk_[REDACTED]", message)
    cleaned = _BEARER_RE.sub("Bearer [REDACTED]", cleaned)
    cleaned = _DSN_CRED_RE.sub(r"\1[REDACTED]\3", cleaned)
    cleaned = _KV_SECRET_RE.sub(r"\1[REDACTED]", cleaned)
    return cleaned


class JsonLogFormatter(logging.Formatter):
    """Compact single-line JSON formatter carrying request_id and safe metadata."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=timezone.utc)
            .isoformat()
            .replace("+00:00", "Z"),
            "level": record.levelname,
            "logger": record.name,
            "message": redact_sensitive_text(record.getMessage()),
            "request_id": request_id_var.get(),
        }
        for key in _SAFE_EXTRA_FIELDS:
            val = getattr(record, key, None)
            if val is not None:
                payload[key] = val
        if record.exc_info:
            payload["exception"] = redact_sensitive_text(
                self.formatException(record.exc_info)
            )
        return json.dumps(payload, ensure_ascii=True, separators=(",", ":"))


class _RedactingTextFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return redact_sensitive_text(super().format(record))


def configure_logging(*, level: str = "INFO", log_format: str = "json") -> None:
    """Configure root logger idempotently without duplicating handlers."""
    root = logging.getLogger()
    resolved_level = getattr(logging, level.upper(), logging.INFO)
    root.setLevel(resolved_level)

    formatter: logging.Formatter
    if log_format == "text":
        formatter = _RedactingTextFormatter(
            "%(asctime)s %(levelname)s [%(name)s] %(message)s"
        )
    else:
        formatter = JsonLogFormatter()

    if root.handlers:
        for handler in root.handlers:
            handler.setFormatter(formatter)
        return

    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(formatter)
    root.addHandler(stream_handler)
