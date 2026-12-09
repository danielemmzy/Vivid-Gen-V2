"""Bounded read-only reconciliation of legacy storage object sizes."""

import asyncio
from datetime import UTC, datetime

from sqlalchemy import select

from app.core.database import system_session
from app.core.logging import get_logger
from app.models.stored_file import StoredFile
from app.services.storage.s3 import object_size

logger = get_logger(__name__)


def apply_size_reconciliation(record: StoredFile, *, size_bytes: int | None, now: datetime) -> None:
    record.last_reconciled_at = now
    if size_bytes is None or size_bytes < 0:
        record.reconciliation_error = "object_size_unavailable"
        return
    record.size_bytes = int(size_bytes)
    record.size_verified_at = now
    record.status = "available"
    record.reconciliation_error = None


async def reconcile_stored_file_sizes(*, limit: int = 100) -> int:
    """HEAD legacy objects and persist verified byte sizes; never mutate S3."""
    checked = 0
    async with system_session() as session:
        records = (await session.execute(
            select(StoredFile)
            .where(
                StoredFile.status == "reconciliation_required",
                StoredFile.size_bytes.is_(None),
            )
            .order_by(StoredFile.created_at.asc())
            .limit(limit)
            .with_for_update(skip_locked=True)
        )).scalars().all()
        for record in records:
            checked_at = datetime.now(UTC)
            try:
                size = await asyncio.to_thread(object_size, record.storage_key)
            except Exception as exc:  # preserve uncertainty; retry in a later bounded sweep
                record.last_reconciled_at = checked_at
                record.reconciliation_error = type(exc).__name__
                logger.warning(
                    "stored_file_size_reconciliation_deferred",
                    stored_file_id=record.id,
                    reason=type(exc).__name__,
                )
                checked += 1
                continue
            apply_size_reconciliation(record, size_bytes=size, now=checked_at)
            checked += 1
        await session.commit()
    return checked
