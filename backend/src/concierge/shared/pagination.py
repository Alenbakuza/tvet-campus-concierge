"""Keyset pagination (section 7.1): ?limit=50&cursor=<opaque> -> {"items": [...], "next_cursor": ...}."""

from __future__ import annotations

import base64
import json
from typing import Any, Generic, TypeVar

from pydantic import BaseModel

from concierge.shared.errors import ValidationFailed, field_error

T = TypeVar("T")
MAX_LIMIT = 200


class Page(BaseModel, Generic[T]):  # noqa: UP046 - pydantic generic model
    items: list[T]
    next_cursor: str | None = None


def encode_cursor(values: dict[str, Any]) -> str:
    return base64.urlsafe_b64encode(json.dumps(values, default=str).encode()).decode().rstrip("=")


def decode_cursor(cursor: str | None) -> dict[str, Any] | None:
    if not cursor:
        return None
    try:
        pad = "=" * (-len(cursor) % 4)
        data = json.loads(base64.urlsafe_b64decode(cursor + pad))
        if not isinstance(data, dict):
            raise ValueError
        return data
    except ValueError as exc:
        raise ValidationFailed(errors=[field_error("cursor", "INVALID_CURSOR", "The page cursor is not valid")]) from exc


def clamp_limit(limit: int) -> int:
    if limit < 1 or limit > MAX_LIMIT:
        raise ValidationFailed(errors=[field_error("limit", "OUT_OF_RANGE", f"Limit must be between 1 and {MAX_LIMIT}")])
    return limit
