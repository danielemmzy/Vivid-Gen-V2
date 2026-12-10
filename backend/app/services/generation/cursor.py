"""Opaque, filter-bound cursors for live generation-library pagination."""

from __future__ import annotations

import base64
import hashlib
import json
from datetime import datetime

from app.core.exceptions import InvalidGenerationParamsError

MAX_CURSOR_LENGTH = 512


def _filter_fingerprint(
    *, query: str | None, generation_type: str | None, status: str,
) -> str:
    canonical = json.dumps(
        [query.strip() if query and query.strip() else None, generation_type, status],
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()[:20]


def encode_generation_cursor(
    *, created_at: datetime, generation_id: str,
    query: str | None, generation_type: str | None, status: str,
) -> str:
    if created_at.tzinfo is None or not generation_id:
        raise ValueError("A generation cursor requires an aware timestamp and id")
    payload = {
        "v": 1,
        "created_at": created_at.isoformat(),
        "id": generation_id,
        "filters": _filter_fingerprint(
            query=query, generation_type=generation_type, status=status,
        ),
    }
    encoded = base64.urlsafe_b64encode(
        json.dumps(payload, separators=(",", ":")).encode("utf-8")
    ).decode("ascii").rstrip("=")
    if len(encoded) > MAX_CURSOR_LENGTH:
        raise ValueError("Generation cursor exceeds the supported size")
    return encoded


def decode_generation_cursor(
    cursor: str,
    *, query: str | None, generation_type: str | None, status: str,
) -> tuple[datetime, str]:
    try:
        if not cursor or len(cursor) > MAX_CURSOR_LENGTH:
            raise ValueError
        raw = base64.b64decode(cursor + "=" * (-len(cursor) % 4), altchars=b"-_", validate=True)
        payload = json.loads(raw)
        if not isinstance(payload, dict) or payload.get("v") != 1:
            raise ValueError
        generation_id = payload.get("id")
        if not isinstance(generation_id, str) or not generation_id or len(generation_id) > 128:
            raise ValueError
        created_at = datetime.fromisoformat(payload["created_at"])
        if created_at.tzinfo is None:
            raise ValueError
        expected = _filter_fingerprint(
            query=query, generation_type=generation_type, status=status,
        )
        if payload.get("filters") != expected:
            raise ValueError
    except (ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
        raise InvalidGenerationParamsError(
            "Generation page cursor is invalid or does not match the active filters",
        ) from exc
    return created_at, generation_id
