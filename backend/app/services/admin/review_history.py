from collections.abc import Iterable
from datetime import datetime
import re
from typing import Any


def evidence_event_id(idempotency_key: str) -> str:
    key = idempotency_key.strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{8,64}", key):
        raise ValueError("A valid Idempotency-Key is required for evidence entry")
    return "revent_" + key


def evidence_event_matches(
    event: Any, *, case_id: str, actor_id: str, details: dict[str, str],
) -> bool:
    return (
        event.case_id == case_id
        and event.actor_id == actor_id
        and event.action == "evidence_added"
        and event.details_json == details
    )


def serialize_admin_history(
    case_ids: Iterable[str], events: Iterable[Any],
) -> dict[str, list[dict[str, Any]]]:
    """Group already-ordered append-only admin events for queue responses."""
    grouped: dict[str, list[dict[str, Any]]] = {case_id: [] for case_id in case_ids}
    for event in events:
        if event.case_id not in grouped:
            continue
        created_at = event.created_at
        if isinstance(created_at, datetime):
            created_at = created_at.isoformat()
        grouped[event.case_id].append({
            "actor_id": event.actor_id,
            "actor_role": event.actor_role,
            "action": event.action,
            "details": event.details_json,
            "created_at": created_at,
        })
    return grouped
