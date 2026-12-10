"""Ownership and validation checks for user supplied direct-upload keys."""
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import InvalidGenerationParamsError
from app.models.temporary_upload import TemporaryUpload


def validated_upload_key(
    *, input_prefix: str, user_id: str, purpose: str, upload_id: str,
    sha256: str, extension: str,
) -> str:
    suffix = (extension if extension.startswith(".") else Path(extension).suffix).lower()[:10] or ".upload"
    return (
        f"{input_prefix.rstrip('/')}/{user_id}/verified/{purpose}/"
        f"{upload_id}-{sha256}{suffix}"
    )


async def require_validated_direct_uploads(
    session: AsyncSession, *, user_id: str, keys: list[str | None],
    attach: bool = False, project_id: str | None = None,
) -> None:
    input_root = f"{settings.s3_input_prefix.rstrip('/')}/{user_id}"
    direct_prefix = f"{input_root}/direct/"
    verified_prefix = f"{input_root}/verified/"
    for key in dict.fromkeys(
        candidate for candidate in keys
        if candidate and (candidate.startswith(direct_prefix) or candidate.startswith(verified_prefix))
    ):
        record = (await session.execute(
            select(TemporaryUpload).where(
                or_(TemporaryUpload.object_key == key, TemporaryUpload.source_object_key == key),
                TemporaryUpload.user_id == user_id,
            ).with_for_update()
        )).scalar_one_or_none()
        if record and record.source_object_key == key and record.object_key != key:
            raise InvalidGenerationParamsError(
                "Use the verified upload key returned after validation.",
                details={"upload_status": record.status, "validated_key": record.object_key},
            )
        if (
            not record
            or not key.startswith(verified_prefix)
            or record.status not in {"validated", "attached"}
            or (record.status == "validated" and record.expires_at <= datetime.now(UTC))
        ):
            raise InvalidGenerationParamsError(
                "Verify this upload before using it. Re-upload the file if verification expired.",
                details={"upload_status": record.status if record else "untracked"},
            )
        if project_id and record.attached_project_id and record.attached_project_id != project_id:
            raise InvalidGenerationParamsError(
                "This upload is already attached to another project.",
                details={"upload_status": record.status},
            )
        if attach:
            record.status = "attached"
            record.attached_at = record.attached_at or datetime.now(UTC)
            if project_id:
                record.attached_project_id = project_id
