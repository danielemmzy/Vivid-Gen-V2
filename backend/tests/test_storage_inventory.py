from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.core.exceptions import StoredFileConflictError
from app.jobs.storage_inventory import (
    apply_size_reconciliation,
    apply_size_reconciliation_failure,
    size_reconciliation_backoff,
    size_reconciliation_due,
)
from app.services.storage.inventory import merge_registration
from app.services.storage.lifecycle import (
    permanent_delete_transition,
    restore_transition,
    trash_transition,
)
from app.services.storage.usage import summarize_storage_usage


def _record(**overrides):
    values = {
        "user_id": "user_1",
        "project_id": None,
        "storage_key": "uploads/user_1/direct/file.bin",
        "content_type": None,
        "size_bytes": None,
        "size_verified_at": None,
        "status": "reconciliation_required",
        "last_reconciled_at": None,
        "reconciliation_error": "backfill pending",
        "category": "upload",
        "source_record_type": "asset",
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_verified_registration_resolves_unknown_legacy_size():
    record = _record()
    now = datetime(2026, 12, 8, tzinfo=UTC)

    result = merge_registration(
        record,
        user_id="user_1",
        project_id="project_1",
        storage_key="uploads/user_1/direct/file.bin",
        content_type="image/png",
        size_bytes=4096,
        now=now,
    )

    assert result is record
    assert record.project_id == "project_1"
    assert record.content_type == "image/png"
    assert record.size_bytes == 4096
    assert record.size_verified_at == now
    assert record.status == "available"
    assert record.reconciliation_error is None


def test_repeated_registration_keeps_the_canonical_inventory_values():
    record = _record(
        project_id="project_1",
        content_type="image/png",
        size_bytes=4096,
        size_verified_at=datetime(2026, 12, 7, tzinfo=UTC),
        status="available",
        reconciliation_error=None,
    )
    verified_at = record.size_verified_at

    merge_registration(
        record,
        user_id="user_1",
        project_id="project_1",
        storage_key=record.storage_key,
        content_type="image/png",
        size_bytes=4096,
    )

    assert record.size_bytes == 4096
    assert record.size_verified_at == verified_at
    assert record.status == "available"


@pytest.mark.parametrize(
    ("overrides", "user_id", "project_id", "size_bytes"),
    [
        ({}, "other_user", None, 4096),
        ({"project_id": "project_1"}, "user_1", "project_2", 4096),
        ({"size_bytes": 4096, "status": "available"}, "user_1", None, 8192),
        ({"status": "trashed"}, "user_1", None, 4096),
        ({"status": "deletion_pending"}, "user_1", None, 4096),
        ({"status": "deleted"}, "user_1", None, 4096),
    ],
)
def test_registration_rejects_ownership_size_or_lifecycle_conflicts(overrides, user_id, project_id, size_bytes):
    record = _record(**overrides)
    with pytest.raises(StoredFileConflictError):
        merge_registration(
            record,
            user_id=user_id,
            project_id=project_id,
            storage_key=record.storage_key,
            content_type="image/png",
            size_bytes=size_bytes,
        )


def test_registration_rejects_negative_verified_size():
    with pytest.raises(StoredFileConflictError):
        merge_registration(
            _record(),
            user_id="user_1",
            project_id=None,
            storage_key="uploads/user_1/direct/file.bin",
            content_type="image/png",
            size_bytes=-1,
        )


def test_usage_summary_counts_persistent_files_and_marks_unknown_sizes_incomplete():
    summary = summarize_storage_usage(
        [
            ("upload", "available", 1024, 2),
            ("render", "trashed", 4096, 1),
            ("generated", "reconciliation_required", None, 3),
            ("upload", "deleted", 999, 1),
        ],
        temporary_reserved_bytes=8192,
        temporary_upload_count=2,
    )

    assert summary == {
        "persistent_bytes": 5120,
        "persistent_file_count": 6,
        "known_file_count": 3,
        "unverified_file_count": 3,
        "incomplete": True,
        "categories": {
            "render": {"bytes": 4096, "file_count": 1, "unverified_file_count": 0},
            "upload": {"bytes": 1024, "file_count": 2, "unverified_file_count": 0},
            "generated": {"bytes": 0, "file_count": 3, "unverified_file_count": 3},
        },
        "temporary_uploads": {"reserved_bytes": 8192, "count": 2},
    }


def test_usage_summary_does_not_count_deleted_files_or_negative_sizes():
    summary = summarize_storage_usage(
        [("upload", "deleted", 100, 1), ("upload", "available", -1, 1)],
        temporary_reserved_bytes=0,
        temporary_upload_count=0,
    )

    assert summary["persistent_bytes"] == 0
    assert summary["known_file_count"] == 0
    assert summary["unverified_file_count"] == 1
    assert summary["incomplete"] is True


def test_trash_sets_a_30_day_deadline_and_repeated_trash_is_idempotent():
    record = _record(status="available")
    now = datetime(2026, 12, 8, tzinfo=UTC)

    trash_transition(record, now=now)
    deadline = record.retention_until
    trash_transition(record, now=now)

    assert record.status == "trashed"
    assert record.trashed_at == now
    assert deadline == datetime(2027, 1, 7, tzinfo=UTC)
    assert record.retention_until == deadline


def test_restore_is_idempotent_before_deadline_and_rejects_expired_trash():
    record = _record(
        status="trashed",
        trashed_at=datetime(2026, 12, 1, tzinfo=UTC),
        retention_until=datetime(2026, 12, 31, tzinfo=UTC),
        deleted_at=None,
    )
    restore_transition(record, now=datetime(2026, 12, 8, tzinfo=UTC))
    restore_transition(record, now=datetime(2026, 12, 8, tzinfo=UTC))

    assert record.status == "available"
    assert record.trashed_at is None
    assert record.retention_until is None

    expired = _record(
        status="trashed",
        trashed_at=datetime(2026, 11, 1, tzinfo=UTC),
        retention_until=datetime(2026, 12, 1, tzinfo=UTC),
    )
    with pytest.raises(StoredFileConflictError):
        restore_transition(expired, now=datetime(2026, 12, 8, tzinfo=UTC))


def test_reconciliation_marks_verified_size_available_and_preserves_unknowns():
    now = datetime(2026, 12, 8, tzinfo=UTC)
    record = _record()
    apply_size_reconciliation(record, size_bytes=123456, now=now)
    assert record.size_bytes == 123456
    assert record.size_verified_at == now
    assert record.status == "available"
    assert record.reconciliation_error is None

    missing = _record()
    apply_size_reconciliation(missing, size_bytes=None, now=now)
    assert missing.size_bytes is None
    assert missing.status == "reconciliation_required"
    assert missing.reconciliation_error == "object_size_unavailable"


def test_reconciliation_backoff_is_exponential_bounded_and_retryable():
    now = datetime(2026, 12, 8, tzinfo=UTC)
    record = _record(metadata_json={})

    apply_size_reconciliation_failure(record, error="TimeoutError", now=now)
    retry = record.metadata_json["size_reconciliation"]
    assert retry["attempts"] == 1
    assert datetime.fromisoformat(retry["next_attempt_at"]) == now.replace(minute=now.minute + 1)
    assert not size_reconciliation_due(record.metadata_json, now=now)
    assert size_reconciliation_due(record.metadata_json, now=now + timedelta(minutes=1))
    assert size_reconciliation_due({"size_reconciliation": {"next_attempt_at": "malformed"}}, now=now)

    for attempt in range(2, 20):
        apply_size_reconciliation_failure(record, error="TimeoutError", now=now)
    assert size_reconciliation_backoff(19) == timedelta(hours=24)
    assert record.size_bytes is None
    assert record.status == "reconciliation_required"


def test_success_clears_unknown_size_retry_schedule():
    now = datetime(2026, 12, 8, tzinfo=UTC)
    record = _record(metadata_json={"size_reconciliation": {"attempts": 4, "next_attempt_at": "later"}})
    apply_size_reconciliation(record, size_bytes=128, now=now)
    assert "size_reconciliation" not in record.metadata_json


def test_permanent_delete_is_only_eligible_after_retention_and_is_idempotent():
    record = _record(
        status="trashed",
        trashed_at=datetime(2026, 12, 1, tzinfo=UTC),
        retention_until=datetime(2026, 12, 31, tzinfo=UTC),
    )
    with pytest.raises(StoredFileConflictError):
        permanent_delete_transition(record, now=datetime(2026, 12, 30, tzinfo=UTC))

    permanent_delete_transition(record, now=datetime(2026, 12, 31, tzinfo=UTC))
    permanent_delete_transition(record, now=datetime(2027, 1, 1, tzinfo=UTC))
    assert record.status == "deletion_pending"
