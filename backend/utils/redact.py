"""Secret redaction for logs, DB writes, and WebSocket emission."""

from __future__ import annotations

import re
from typing import Any

# Keys whose values should be fully redacted
_SENSITIVE_KEYS = re.compile(r"(api_key|authorization|token|secret|password|credential)", re.IGNORECASE)

# Patterns that look like API keys in string values
_KEY_PATTERNS = re.compile(r"(sk-[a-zA-Z0-9]{10,}|Bearer\s+[a-zA-Z0-9._\-]+)", re.IGNORECASE)


def redact_payload(data: Any) -> Any:
    """Recursively redact sensitive fields from a dict/list payload.

    Returns a new structure — does not mutate the input.
    """
    if isinstance(data, dict):
        return {k: _redact_value(k, v) for k, v in data.items()}
    if isinstance(data, list):
        return [redact_payload(item) for item in data]
    return data


def _redact_value(key: str, value: Any) -> Any:
    """Redact a single value based on its key name."""
    if _SENSITIVE_KEYS.search(key):
        return "***REDACTED***"
    if isinstance(value, dict):
        return redact_payload(value)
    if isinstance(value, list):
        return [redact_payload(item) for item in value]
    if isinstance(value, str):
        return _redact_string(value)
    return value


def _redact_string(value: str) -> str:
    """Redact inline API key patterns from string values."""
    return _KEY_PATTERNS.sub("***REDACTED***", value)
