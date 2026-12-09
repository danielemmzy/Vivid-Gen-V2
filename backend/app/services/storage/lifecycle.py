"""Pure lifecycle transitions for recoverable stored-file trash."""

from datetime import UTC, datetime, timedelta

from app.core.exceptions import StoredFileConflictError

TRASH_RETENTION = timedelta(days=30)


def trash_transition(record, *, now: datetime | None = None):
    """Move an available inventory row to trash once; preserve its deadline."""
    now = now or datetime.now(UTC)
    if record.status == "trashed":
        return record
    if record.status != "available":
        raise StoredFileConflictError("Only an available file can be moved to trash")
    record.status = "trashed"
    record.trashed_at = now
    record.retention_until = now + TRASH_RETENTION
    record.deleted_at = None
    return record


def restore_transition(record, *, now: datetime | None = None):
    """Restore a trashed row before expiry; actual quota checks belong to caller."""
    now = now or datetime.now(UTC)
    if record.status == "available":
        return record
    if record.status != "trashed" or not record.retention_until:
        raise StoredFileConflictError("This file cannot be restored")
    if now >= record.retention_until:
        raise StoredFileConflictError("The recovery period has expired")
    record.status = "available"
    record.trashed_at = None
    record.retention_until = None
    record.deleted_at = None
    return record


def permanent_delete_transition(record, *, now: datetime | None = None):
    """Mark deletion eligibility only after retention; does not delete storage."""
    now = now or datetime.now(UTC)
    if record.status in {"deletion_pending", "deleted"}:
        return record
    if record.status != "trashed" or not record.retention_until:
        raise StoredFileConflictError("Only trashed files can be permanently deleted")
    if now < record.retention_until:
        raise StoredFileConflictError("The 30-day recovery period has not expired")
    record.status = "deletion_pending"
    return record
