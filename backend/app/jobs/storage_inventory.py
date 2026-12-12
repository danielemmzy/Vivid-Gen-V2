"""Bounded read-only reconciliation of legacy storage object sizes."""

import asyncio
from datetime import UTC, datetime, timedelta

from sqlalchemy import DateTime, case, func, select

from app.core.database import system_session
from app.core.logging import get_logger
from app.models.stored_file import StoredFile
from app.services.storage.s3 import object_size

logger = get_logger(__name__)

_RECONCILIATION_RETRY_KEY = "size_reconciliation"
_RECONCILIATION_BACKOFF_BASE = timedelta(minutes=1)
_RECONCILIATION_BACKOFF_MAX = timedelta(hours=24)


def size_reconciliation_backoff(attempt: int) -> timedelta:
    """Exponential retry delay, capped so permanently unreadable rows rotate."""
    attempt = max(1, int(attempt))
    multiplier = 2 ** min(attempt - 1, 20)
    return min(_RECONCILIATION_BACKOFF_BASE * multiplier, _RECONCILIATION_BACKOFF_MAX)


def size_reconciliation_due(metadata: dict | None, *, now: datetime) -> bool:
    retry = (metadata or {}).get(_RECONCILIATION_RETRY_KEY)
    if not isinstance(retry, dict) or not retry.get("next_attempt_at"):
        return True
    try:
        next_attempt_at = datetime.fromisoformat(retry["next_attempt_at"])
    except (TypeError, ValueError):
        # Malformed retry metadata must not strand a legacy inventory row.
        return True
    if next_attempt_at.tzinfo is None:
        next_attempt_at = next_attempt_at.replace(tzinfo=UTC)
    if now.tzinfo is None:
        now = now.replace(tzinfo=UTC)
    return next_attempt_at <= now


def apply_size_reconciliation_failure(record: StoredFile, *, error: str, now: datetime) -> None:
    previous = (record.metadata_json or {}).get(_RECONCILIATION_RETRY_KEY)
    attempts = int(previous.get("attempts", 0)) + 1 if isinstance(previous, dict) else 1
    delay = size_reconciliation_backoff(attempts)
    record.last_reconciled_at = now
    record.reconciliation_error = error
    record.metadata_json = {
        **(record.metadata_json or {}),
        _RECONCILIATION_RETRY_KEY: {
            "attempts": attempts,
            "next_attempt_at": (now + delay).isoformat(),
        },
    }


def apply_size_reconciliation(record: StoredFile, *, size_bytes: int | None, now: datetime) -> None:
    record.last_reconciled_at = now
    if size_bytes is None or size_bytes < 0:
        record.reconciliation_error = "object_size_unavailable"
        return
    record.size_bytes = int(size_bytes)
    record.size_verified_at = now
    record.status = "available"
    record.reconciliation_error = None
    metadata = getattr(record, "metadata_json", None)
    if metadata and _RECONCILIATION_RETRY_KEY in metadata:
        record.metadata_json = {
            key: value for key, value in metadata.items()
            if key != _RECONCILIATION_RETRY_KEY
        }


async def reconcile_stored_file_sizes(*, limit: int = 100) -> int:
    """HEAD legacy objects and persist verified byte sizes; never mutate S3.

    Failed HEADs are delayed with bounded exponential backoff so they cannot
    occupy every sweep page. Object-store calls happen outside DB transactions;
    each result is applied only after a fresh, locked row-state check.
    """
    checked = 0
    async with system_session() as session:
        now = datetime.now(UTC)
        next_attempt_at = StoredFile.metadata_json[_RECONCILIATION_RETRY_KEY]["next_attempt_at"].as_string()
        valid_timestamp = next_attempt_at.op("~")(
            r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
        )
        due = case(
            (valid_timestamp, next_attempt_at.cast(DateTime(timezone=True)) <= now),
            else_=True,
        )
        candidates = (await session.execute(
            select(StoredFile)
            .where(
                StoredFile.status == "reconciliation_required",
                StoredFile.size_bytes.is_(None),
                due,
            )
            .order_by(
                func.coalesce(StoredFile.last_reconciled_at, StoredFile.created_at).asc(),
                StoredFile.id.asc(),
            )
            .limit(limit)
        )).scalars().all()
        await session.commit()

    for candidate in candidates:
        checked_at = datetime.now(UTC)
        try:
            size = await asyncio.to_thread(object_size, candidate.storage_key)
            error = None
        except Exception as exc:  # noqa: BLE001 - storage failures must retain unknown state
            size = None
            error = type(exc).__name__
        if size is None or (isinstance(size, int) and size < 0):
            error = error or "ObjectSizeUnavailable"

        async with system_session() as session:
            record = (await session.execute(
                select(StoredFile)
                .where(
                    StoredFile.id == candidate.id,
                    StoredFile.status == "reconciliation_required",
                    StoredFile.size_bytes.is_(None),
                )
                .with_for_update(skip_locked=True)
                .execution_options(populate_existing=True)
            )).scalar_one_or_none()
            if not record or not size_reconciliation_due(record.metadata_json, now=checked_at):
                await session.commit()
                continue
            if error:
                apply_size_reconciliation_failure(record, error=error, now=checked_at)
                logger.warning(
                    "stored_file_size_reconciliation_deferred",
                    stored_file_id=record.id,
                    reason=error,
                )
            else:
                apply_size_reconciliation(record, size_bytes=size, now=checked_at)
            await session.commit()
            checked += 1
    return checked
