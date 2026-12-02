from __future__ import annotations

import logging
import re
from typing import Any


SECRET_PATTERNS = [
    re.compile(r"(access_token|api_key|api_secret|secret_key|password|authorization|token)\s*[=:]\s*['\"]?([A-Za-z0-9._\-+/=]{6,})['\"]?", re.IGNORECASE),
    re.compile(r"(Bearer\s+)([A-Za-z0-9._\-+/=]{6,})", re.IGNORECASE),
]


def redact_secrets(message: str) -> str:
    """Redact sensitive tokens, API keys, and credentials from log strings."""
    redacted = message
    for pattern in SECRET_PATTERNS:
        redacted = pattern.sub(lambda m: f"{m.group(1)}=***REDACTED***", redacted)
    return redacted


class RedactingFilter(logging.Filter):
    """Logging filter that strips secrets from formatted log records."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = redact_secrets(record.msg)
        if record.args:
            if isinstance(record.args, tuple):
                record.args = tuple(
                    redact_secrets(a) if isinstance(a, str) else a for a in record.args
                )
            elif isinstance(record.args, dict):
                record.args = {
                    k: redact_secrets(v) if isinstance(v, str) else v
                    for k, v in record.args.items()
                }
        return True


def configure_logging(level: str = "INFO") -> None:
    """Configure root logger with secret redaction."""
    root = logging.getLogger()
    if not root.handlers:
        handler = logging.StreamHandler()
        formatter = logging.Formatter(
            "%(asctime)s | %(levelname)s | %(name)s | %(message)s"
        )
        handler.setFormatter(formatter)
        handler.addFilter(RedactingFilter())
        root.addHandler(handler)
    else:
        for h in root.handlers:
            h.addFilter(RedactingFilter())
    root.setLevel(getattr(logging, level.upper(), logging.INFO))


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)


def sanitize_dict_for_log(payload: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of dict with secret-like keys masked."""
    secret_keys = {"token", "access_token", "api_key", "api_secret", "secret", "password", "client_id"}
    out: dict[str, Any] = {}
    for k, v in payload.items():
        if any(sk in k.lower() for sk in secret_keys) and v:
            out[k] = "***REDACTED***"
        else:
            out[k] = v
    return out
