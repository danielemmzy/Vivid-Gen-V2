"""Filter-bound keyset cursors for the account storage library."""

from __future__ import annotations

import base64
import hashlib
import json
from datetime import datetime

from app.core.exceptions import InvalidGenerationParamsError

MAX_CURSOR_LENGTH = 512


def _filter_fingerprint(*, category: str | None, query: str | None) -> str:
    canonical = json.dumps(
        [category, query.strip() if query and query.strip() else None],
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()[:20]


def encode_file_cursor(
    *, created_at: datetime, file_id: str, category: str | None, query: str | None
) -> str:
    if created_at.tzinfo is None or not file_id:
        raise ValueError("A stored-file cursor requires an aware timestamp and id")
    payload = {
        "v": 1,
        "created_at": created_at.isoformat(),
        "id": file_id,
        "filters": _filter_fingerprint(category=category, query=query),
    }
    encoded = base64.urlsafe_b64encode(
        json.dumps(payload, separators=(",", ":")).encode("utf-8")
    ).decode("ascii").rstrip("=")
    if len(encoded) > MAX_CURSOR_LENGTH:
        raise ValueError("Stored-file cursor exceeds the supported size")
    return encoded


def decode_file_cursor(
    cursor: str, *, category: str | None, query: str | None
) -> tuple[datetime, str]:
    try:
        if not cursor or len(cursor) > MAX_CURSOR_LENGTH:
            raise ValueError
        raw = base64.b64decode(
            cursor + "=" * (-len(cursor) % 4), altchars=b"-_", validate=True
        )
        payload = json.loads(raw)
        if not isinstance(payload, dict) or payload.get("v") != 1:
            raise ValueError
        file_id = payload.get("id")
        if not isinstance(file_id, str) or not file_id or len(file_id) > 128:
            raise ValueError
        created_at = datetime.fromisoformat(payload["created_at"])
        if created_at.tzinfo is None:
            raise ValueError
        expected = _filter_fingerprint(category=category, query=query)
        if payload.get("filters") != expected:
            raise ValueError
    except (ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
        raise InvalidGenerationParamsError(
            "Stored-file page cursor is invalid or does not match the active filters"
        ) from exc
    return created_at, file_id
