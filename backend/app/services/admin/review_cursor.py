"""Filter-bound cursor helpers for the persistent admin review queue."""

from __future__ import annotations

import base64
import hashlib
import json
from datetime import datetime

from app.core.exceptions import InvalidGenerationParamsError

MAX_CURSOR_LENGTH = 512


def _filter_fingerprint(status: str | None, query: str | None) -> str:
    canonical = [status, query.strip().casefold() if query and query.strip() else None]
    return hashlib.sha256(json.dumps(canonical, separators=(",", ":")).encode()).hexdigest()[:20]


def encode_review_cursor(
    *, detected_at: datetime, case_id: str, status: str | None, query: str | None,
) -> str:
    if detected_at.tzinfo is None or not case_id:
        raise ValueError("A review cursor requires an aware timestamp and case id")
    payload = {
        "v": 1,
        "detected_at": detected_at.isoformat(),
        "id": case_id,
        "filters": _filter_fingerprint(status, query),
    }
    encoded = base64.urlsafe_b64encode(
        json.dumps(payload, separators=(",", ":")).encode("utf-8")
    ).decode("ascii").rstrip("=")
    if len(encoded) > MAX_CURSOR_LENGTH:
        raise ValueError("Review cursor exceeds the supported size")
    return encoded


def decode_review_cursor(
    cursor: str, *, status: str | None, query: str | None,
) -> tuple[datetime, str]:
    try:
        if not cursor or len(cursor) > MAX_CURSOR_LENGTH:
            raise ValueError
        raw = base64.b64decode(cursor + "=" * (-len(cursor) % 4), altchars=b"-_", validate=True)
        payload = json.loads(raw)
        if not isinstance(payload, dict) or payload.get("v") != 1:
            raise ValueError
        case_id = payload.get("id")
        if not isinstance(case_id, str) or not case_id or len(case_id) > 128:
            raise ValueError
        detected_at = datetime.fromisoformat(payload["detected_at"])
        if detected_at.tzinfo is None or payload.get("filters") != _filter_fingerprint(status, query):
            raise ValueError
    except (ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
        raise InvalidGenerationParamsError(
            "Review queue cursor is invalid or does not match the active status filter"
        ) from exc
    return detected_at, case_id
