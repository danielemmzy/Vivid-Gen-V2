"""Transactional registry for persistent Vivid-managed storage objects."""

from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import StoredFileConflictError
from app.models.stored_file import StoredFile


def merge_registration(
    record: StoredFile,
    *,
    user_id: str,
    project_id: str | None,
    storage_key: str,
    content_type: str | None,
    size_bytes: int | None,
    now: datetime | None = None,
) -> StoredFile:
    """Merge repeated domain references without reviving trash or losing size."""
    if record.user_id != user_id or record.storage_key != storage_key:
        raise StoredFileConflictError("This storage object is already owned by another account")
    if record.project_id and project_id and record.project_id != project_id:
        raise StoredFileConflictError("This storage object is already linked to another project")
    if record.status in {"trashed", "deletion_pending", "deleted"}:
        raise StoredFileConflictError("A trashed or deleted file must be restored through its recovery workflow")
    if size_bytes is not None and size_bytes < 0:
        raise StoredFileConflictError("Verified file size cannot be negative")
    if record.size_bytes is not None and size_bytes is not None and int(record.size_bytes) != int(size_bytes):
        raise StoredFileConflictError("The verified size conflicts with the stored-file inventory")
    if record.content_type and content_type and record.content_type != content_type:
        raise StoredFileConflictError("The verified content type conflicts with the stored-file inventory")

    now = now or datetime.now(UTC)
    if record.project_id is None and project_id is not None:
        record.project_id = project_id
    if record.content_type is None and content_type is not None:
        record.content_type = content_type
    if record.size_bytes is None and size_bytes is not None:
        record.size_bytes = int(size_bytes)
        record.size_verified_at = now
        record.status = "available"
        record.reconciliation_error = None
    elif record.status == "reconciliation_required":
        record.last_reconciled_at = now
    return record


async def register_stored_file(
    session: AsyncSession,
    *,
    user_id: str,
    storage_key: str,
    category: str,
    source_record_type: str,
    source_record_id: str | None = None,
    project_id: str | None = None,
    content_type: str | None = None,
    size_bytes: int | None = None,
    metadata: dict | None = None,
) -> tuple[StoredFile, bool]:
    """Insert or safely reconcile one persistent object; caller owns commit."""
    if not storage_key or len(storage_key) > 1024:
        raise StoredFileConflictError("A valid storage key is required")
    if size_bytes is not None and size_bytes < 0:
        raise StoredFileConflictError("Verified file size cannot be negative")

    record = (await session.execute(
        select(StoredFile).where(StoredFile.storage_key == storage_key).with_for_update()
    )).scalar_one_or_none()
    if record:
        return merge_registration(
            record,
            user_id=user_id,
            project_id=project_id,
            storage_key=storage_key,
            content_type=content_type,
            size_bytes=size_bytes,
        ), False

    now = datetime.now(UTC)
    record_id = "stored_" + uuid4().hex
    result = await session.execute(
        pg_insert(StoredFile)
        .values(
            id=record_id,
            user_id=user_id,
            project_id=project_id,
            storage_key=storage_key,
            category=category,
            source_record_type=source_record_type,
            source_record_id=source_record_id,
            content_type=content_type,
            size_bytes=size_bytes,
            size_verified_at=now if size_bytes is not None else None,
            status="available" if size_bytes is not None else "reconciliation_required",
            metadata_json=metadata,
        )
        .on_conflict_do_nothing(index_elements=["storage_key"])
    )
    if result.rowcount:
        record = (await session.execute(
            select(StoredFile).where(StoredFile.id == record_id)
        )).scalar_one()
        return record, True

    record = (await session.execute(
        select(StoredFile).where(StoredFile.storage_key == storage_key).with_for_update()
    )).scalar_one()
    return merge_registration(
        record,
        user_id=user_id,
        project_id=project_id,
        storage_key=storage_key,
        content_type=content_type,
        size_bytes=size_bytes,
    ), False
