from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from app.services.admin.review_history import (
    evidence_event_id,
    evidence_event_matches,
    serialize_admin_history,
)


def test_serialize_admin_history_groups_events_and_omits_unrequested_cases():
    created_at = datetime(2026, 12, 8, tzinfo=timezone.utc)
    events = [
        SimpleNamespace(
            case_id="case-a",
            actor_id="admin-1",
            actor_role="admin",
            action="review_started",
            details_json={"next_action": "Check provider attempt"},
            created_at=created_at,
        ),
        SimpleNamespace(
            case_id="not-in-result",
            actor_id="admin-2",
            actor_role="admin",
            action="evidence_added",
            details_json={"note": "ignored"},
            created_at=created_at,
        ),
    ]

    result = serialize_admin_history(["case-a", "case-empty"], events)

    assert result["case-a"] == [{
        "actor_id": "admin-1",
        "actor_role": "admin",
        "action": "review_started",
        "details": {"next_action": "Check provider attempt"},
        "created_at": "2026-12-08T00:00:00+00:00",
    }]
    assert result["case-empty"] == []
    assert "not-in-result" not in result


def test_evidence_idempotency_key_is_validated_and_reused_as_event_identity():
    assert evidence_event_id("uuid_123456") == "revent_uuid_123456"
    with pytest.raises(ValueError, match="Idempotency-Key"):
        evidence_event_id("short")


def test_evidence_retry_matches_same_payload_and_rejects_changed_payload():
    event = SimpleNamespace(
        case_id="case-a",
        actor_id="admin-1",
        action="evidence_added",
        details_json={"evidence_type": "provider", "note": "Request not accepted"},
    )
    assert evidence_event_matches(
        event,
        case_id="case-a",
        actor_id="admin-1",
        details={"evidence_type": "provider", "note": "Request not accepted"},
    )
    assert not evidence_event_matches(
        event,
        case_id="case-a",
        actor_id="admin-1",
        details={"evidence_type": "provider", "note": "Different evidence"},
    )
