"""Issue scoped direct-upload URLs with durable size reservations and a
post-upload content check before the key is treated as a validated asset."""
import asyncio
import hashlib
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import (
    GenerationNotFoundError,
    InvalidGenerationParamsError,
    UnsupportedUploadTypeError,
)
from app.dependencies import current_user_id, db_session, require_verified_email
from app.models.stored_file import StoredFile
from app.models.temporary_upload import TemporaryUpload
from app.services.storage.s3 import (
    download_to_path,
    object_size,
    presign_download,
    presign_upload,
    upload_from_path,
)
from app.services.storage.upload_records import validated_upload_key
from app.services.storage.upload_validation import validate_uploaded_file
from app.services.storage.usage import summarize_storage_usage
from app.services.storage.file_cursor import decode_file_cursor, encode_file_cursor
from app.services.storage.lifecycle import (
    permanent_delete_transition,
    restore_transition,
    trash_transition,
)

router = APIRouter(prefix="/uploads", tags=["uploads"], dependencies=[Depends(require_verified_email)])


def stored_file_payload(record: StoredFile) -> dict:
    metadata = record.metadata_json or {}
    filename = metadata.get("file_name") or metadata.get("original_file_name")
    trashed_at = getattr(record, "trashed_at", None)
    retention_until = getattr(record, "retention_until", None)
    return {
        "id": record.id,
        "project_id": record.project_id,
        "category": record.category,
        "source_record_type": record.source_record_type,
        "source_record_id": record.source_record_id,
        "file_name": filename if isinstance(filename, str) and filename else f"{record.category.title()} file",
        "content_type": record.content_type,
        "size_bytes": int(record.size_bytes) if record.size_bytes is not None else None,
        "size_verified": record.size_bytes is not None and record.size_verified_at is not None,
        "status": record.status,
        "trashed_at": trashed_at.isoformat() if trashed_at else None,
        "retention_until": retention_until.isoformat() if retention_until else None,
        "created_at": record.created_at.isoformat() if record.created_at else None,
    }


@router.get("/files")
async def list_stored_files(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    cursor: str | None = Query(default=None, min_length=1, max_length=512),
    category: str | None = Query(default=None, pattern=r"^(upload|generated|derivative|render|preview|branding)$"),
    view: str = Query(default="active", pattern=r"^(active|trash)$"),
    q: str | None = Query(default=None, min_length=1, max_length=200),
    user_id: str = Depends(current_user_id),
    session: AsyncSession = Depends(db_session),
):
    """Browse saved files; cursor pages remain stable as newer rows are added.

    Offset stays available for legacy clients. Cursor pages are keyset ordered
    by (created_at, id); totals remain live and a refresh is needed to include
    rows inserted before the current cursor.
    """
    if cursor is not None and offset != 0:
        raise InvalidGenerationParamsError(
            "Offset and cursor pagination cannot be combined"
        )
    cursor_after = (
        decode_file_cursor(cursor, category=category, query=q)
        if cursor is not None
        else None
    )
    filters = [
        StoredFile.user_id == user_id,
        (
            StoredFile.status.in_(("trashed", "deletion_pending"))
            if view == "trash"
            else StoredFile.status.in_(("available", "reconciliation_required"))
        ),
    ]
    if category:
        filters.append(StoredFile.category == category)
    if q and q.strip():
        escaped_query = q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{escaped_query}%"
        filters.append(or_(
            StoredFile.category.ilike(pattern, escape="\\"),
            StoredFile.source_record_type.ilike(pattern, escape="\\"),
            StoredFile.content_type.ilike(pattern, escape="\\"),
        ))
    total = int((await session.execute(
        select(func.count(StoredFile.id)).where(*filters)
    )).scalar_one())
    statement = select(StoredFile).where(*filters)
    if cursor_after is not None:
        created_at, file_id = cursor_after
        statement = statement.where(
            or_(
                StoredFile.created_at < created_at,
                and_(StoredFile.created_at == created_at, StoredFile.id < file_id),
            )
        )
    statement = statement.order_by(
        StoredFile.created_at.desc(), StoredFile.id.desc()
    ).limit(limit + 1)
    if cursor_after is None:
        statement = statement.offset(offset)
    rows = list((await session.execute(statement)).scalars().all())
    page = rows[:limit]
    has_more = (
        len(rows) > limit
        if cursor_after is not None
        else offset + len(page) < total
    )
    next_cursor = None
    if has_more and page and page[-1].created_at is not None:
        next_cursor = encode_file_cursor(
            created_at=page[-1].created_at,
            file_id=page[-1].id,
            category=category,
            query=q,
        )
    return {
        "files": [
            stored_file_payload(record)
            for record in page
        ],
        "limit": limit,
        "offset": 0 if cursor_after is not None else offset,
        "total": total,
        "has_more": has_more,
        "next_cursor": next_cursor,
    }


@router.get("/files/{file_id}/download")
async def get_stored_file_download(
    file_id: str,
    user_id: str = Depends(current_user_id),
    session: AsyncSession = Depends(db_session),
):
    record = (await session.execute(
        select(StoredFile).where(
            StoredFile.id == file_id,
            StoredFile.user_id == user_id,
            StoredFile.status == "available",
        )
    )).scalar_one_or_none()
    if not record:
        raise InvalidGenerationParamsError("This saved file is unavailable for download")
    return {"url": presign_download(record.storage_key)}


async def _owned_stored_file(session: AsyncSession, file_id: str, user_id: str) -> StoredFile:
    record = (await session.execute(
        select(StoredFile).where(
            StoredFile.id == file_id,
            StoredFile.user_id == user_id,
        )
    )).scalar_one_or_none()
    if not record:
        raise GenerationNotFoundError("This saved file was not found")
    return record


@router.post("/files/{file_id}/trash")
async def trash_stored_file(
    file_id: str,
    user_id: str = Depends(current_user_id),
    session: AsyncSession = Depends(db_session),
):
    """Move an owned file into its 30-day recovery window."""
    record = await _owned_stored_file(session, file_id, user_id)
    trash_transition(record)
    await session.commit()
    return stored_file_payload(record)


@router.post("/files/{file_id}/restore")
async def restore_stored_file(
    file_id: str,
    user_id: str = Depends(current_user_id),
    session: AsyncSession = Depends(db_session),
):
    """Restore a trashed file before its recovery window closes."""
    record = await _owned_stored_file(session, file_id, user_id)
    restore_transition(record)
    await session.commit()
    return stored_file_payload(record)


@router.delete("/files/{file_id}")
async def permanently_delete_stored_file(
    file_id: str,
    user_id: str = Depends(current_user_id),
    session: AsyncSession = Depends(db_session),
):
    """Mark an expired trashed file for deletion; the sweep removes the object.

    Deletion intent is recorded here and the bytes are removed by the
    maintenance sweep, so an interrupted request cannot orphan an object or
    leave a live reference pointing at already-deleted bytes.
    """
    record = await _owned_stored_file(session, file_id, user_id)
    permanent_delete_transition(record)
    await session.commit()
    return stored_file_payload(record)


@router.get("/storage-usage")
async def storage_usage(
    user_id: str = Depends(current_user_id),
    session: AsyncSession = Depends(db_session),
):
    """Return account storage facts without implying an unapproved quota."""
    inventory_rows = (await session.execute(
        select(
            StoredFile.category,
            StoredFile.status,
            func.sum(StoredFile.size_bytes),
            func.count(StoredFile.id),
        )
        .where(StoredFile.user_id == user_id)
        .group_by(StoredFile.category, StoredFile.status, StoredFile.size_bytes.is_(None))
    )).all()
    temporary_bytes, temporary_count = (await session.execute(
        select(
            func.coalesce(func.sum(TemporaryUpload.declared_size_bytes), 0),
            func.count(TemporaryUpload.id),
        ).where(
            TemporaryUpload.user_id == user_id,
            TemporaryUpload.status.in_(("reserved", "validated")),
            TemporaryUpload.expires_at > datetime.now(UTC),
            TemporaryUpload.attached_at.is_(None),
        )
    )).one()
    result = summarize_storage_usage(
        inventory_rows,
        temporary_reserved_bytes=int(temporary_bytes or 0),
        temporary_upload_count=int(temporary_count or 0),
    )
    return {
        **result,
        "account_quota_bytes": None,
        "account_quota_configured": False,
    }

# Maps an allowed content_type to the extension we'll force the S3 key to
# use, regardless of what the client sent as file_name — this also closes
# the "client controls the extension too" half of the original gap (a
# client could otherwise request content_type=image/png with a .exe
# filename).
_EXTENSION_FOR_CONTENT_TYPE = {
    "image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp", "image/gif": ".gif",
    "video/mp4": ".mp4", "video/quicktime": ".mov", "video/webm": ".webm",
    "video/x-matroska": ".mkv", "video/x-msvideo": ".avi",
    "audio/mpeg": ".mp3", "audio/mp3": ".mp3", "audio/aac": ".aac", "audio/wav": ".wav", "audio/x-wav": ".wav", "audio/mp4": ".m4a",
    "audio/x-m4a": ".m4a", "audio/ogg": ".ogg",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": ".pptx",
}


class PresignRequest(BaseModel):
    file_name: str = Field(min_length=1, max_length=255)
    content_type: str = Field(min_length=1, max_length=128)
    file_size_bytes: int = Field(gt=0)
    purpose: str = Field(default="media", pattern=r"^[a-zA-Z0-9_-]{1,191}$")


@router.post("/presign")
async def presign(
    req: PresignRequest,
    user_id: str = Depends(current_user_id),
    session: AsyncSession = Depends(db_session),
):
    if req.content_type not in settings.allowed_upload_content_types:
        raise UnsupportedUploadTypeError(
            f"content_type '{req.content_type}' is not accepted for uploads",
            details={"content_type": req.content_type, "allowed": settings.allowed_upload_content_types},
        )
    if req.file_size_bytes > settings.max_upload_bytes:
        raise InvalidGenerationParamsError(
            "This file is larger than the upload limit. Choose a smaller file and try again.",
            details={"declared_size_bytes": req.file_size_bytes, "limit_bytes": settings.max_upload_bytes},
        )
    ext = _EXTENSION_FOR_CONTENT_TYPE.get(req.content_type, Path(req.file_name).suffix or ".bin")
    key = f"{settings.s3_input_prefix.rstrip('/')}/{user_id}/direct/{req.purpose}/{uuid4().hex}.{ext.strip('.').lower()[:10]}"
    upload = TemporaryUpload(
        id="upload_" + uuid4().hex,
        user_id=user_id,
        object_key=key,
        purpose=req.purpose,
        declared_size_bytes=req.file_size_bytes,
        declared_content_type=req.content_type,
        status="reserved",
        expires_at=datetime.now(UTC) + timedelta(hours=24),
    )
    session.add(upload)
    await session.commit()
    try:
        url, _ = presign_upload(
            req.content_type, ext, f"{user_id}/{req.purpose}", object_key=key,
        )
    except Exception:
        upload.status = "failed"
        await session.commit()
        raise
    return {"url": url, "key": key, "upload_id": upload.id}


class CompleteUploadRequest(BaseModel):
    upload_id: str = Field(min_length=1, max_length=128)


@router.post("/complete")
async def complete_upload(
    body: CompleteUploadRequest,
    user_id: str = Depends(current_user_id),
    session: AsyncSession = Depends(db_session),
):
    upload = (await session.execute(
        select(TemporaryUpload)
        .where(TemporaryUpload.id == body.upload_id, TemporaryUpload.user_id == user_id)
        .with_for_update()
    )).scalar_one_or_none()
    if not upload:
        raise InvalidGenerationParamsError("Upload reservation not found")
    if upload.status in {"validated", "attached"}:
        return {
            "upload_id": upload.id,
            "key": upload.object_key,
            "status": upload.status,
            "size_bytes": upload.actual_size_bytes,
            "content_type": upload.verified_content_type,
        }
    if upload.status != "reserved":
        raise InvalidGenerationParamsError("This upload reservation is no longer usable", details={"status": upload.status})
    if upload.expires_at <= datetime.now(UTC):
        upload.status = "expired"
        await session.commit()
        raise InvalidGenerationParamsError("This upload expired. Start a new upload and try again.")

    actual_size = await asyncio.to_thread(object_size, upload.object_key)
    if actual_size is None:
        raise InvalidGenerationParamsError("The uploaded file is not available yet. Finish the upload and try again.")
    if actual_size != upload.declared_size_bytes or actual_size > settings.max_upload_bytes:
        upload.status = "invalid"
        upload.actual_size_bytes = actual_size
        await session.commit()
        raise InvalidGenerationParamsError(
            "The uploaded file size did not match the reserved size. Choose the file again and retry.",
            details={"declared_size_bytes": upload.declared_size_bytes, "actual_size_bytes": actual_size},
        )
    suffix = Path(upload.object_key).suffix or ".upload"
    try:
        with tempfile.TemporaryDirectory(prefix="vivid-upload-check-") as tmpdir:
            local_path = str(Path(tmpdir) / ("asset" + suffix))
            await asyncio.to_thread(download_to_path, upload.object_key, local_path)
            valid_contents = await asyncio.to_thread(
                validate_uploaded_file, local_path, upload.declared_content_type,
            )
            digest = await asyncio.to_thread(_sha256_file, local_path) if valid_contents else None
            if valid_contents and digest:
                source_key = upload.object_key
                verified_key = validated_upload_key(
                    input_prefix=settings.s3_input_prefix,
                    user_id=user_id,
                    purpose=upload.purpose,
                    upload_id=upload.id,
                    sha256=digest,
                    extension=suffix,
                )
                await asyncio.to_thread(upload_from_path, local_path, verified_key, upload.declared_content_type)
                if await asyncio.to_thread(object_size, verified_key) != actual_size:
                    raise InvalidGenerationParamsError(
                        "The verified upload could not be confirmed in Vivid storage. Retry validation."
                    )
                pinned_path = str(Path(tmpdir) / ("pinned" + suffix))
                await asyncio.to_thread(download_to_path, verified_key, pinned_path)
                if await asyncio.to_thread(_sha256_file, pinned_path) != digest:
                    raise InvalidGenerationParamsError(
                        "The verified upload changed while being saved. Retry the upload."
                    )
    except Exception:
        # Storage/parser failures are not proof of invalid data. Leave the
        # reservation unresolved so the caller can retry or the cleanup job
        # can reconcile it after expiry.
        raise
    if not valid_contents:
        upload.status = "invalid"
        upload.actual_size_bytes = actual_size
        await session.commit()
        raise InvalidGenerationParamsError(
            "The file contents do not match the selected file type. Choose a valid file and retry.",
            details={"declared_content_type": upload.declared_content_type},
        )

    if not digest:
        raise InvalidGenerationParamsError("The uploaded file could not be pinned safely. Upload it again.")

    upload.actual_size_bytes = actual_size
    upload.verified_content_type = upload.declared_content_type
    upload.source_object_key = source_key
    upload.object_key = verified_key
    upload.validated_sha256 = digest
    upload.status = "validated"
    upload.validated_at = datetime.now(UTC)
    await session.commit()
    return {
        "upload_id": upload.id,
        "key": upload.object_key,
        "status": upload.status,
        "size_bytes": upload.actual_size_bytes,
        "content_type": upload.verified_content_type,
    }


def _sha256_file(path: str) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()
