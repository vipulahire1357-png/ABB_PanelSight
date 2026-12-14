"""Identifier helpers."""
from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone

_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_inspection_id() -> str:
    return datetime.now(timezone.utc).strftime("INS-%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6].upper()


def new_correlation_id() -> str:
    return uuid.uuid4().hex


def validate_identifier(value: str, what: str = "identifier") -> str:
    value = (value or "").strip()
    if not _ID_RE.match(value):
        raise ValueError(f"Invalid {what} {value!r}: use 1-64 chars of letters, digits, '.', '_' or '-'.")
    return value
