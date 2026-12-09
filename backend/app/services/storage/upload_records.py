"""Ownership and validation checks for user supplied direct-upload keys."""
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import InvalidGenerationParamsError
from app.models.temporary_upload import TemporaryUpload


async def require_validated_direct_uploads(
    session: AsyncSession, *, user_id: str, keys: list[str | None],
    attach: bool = False, project_id: str | None = None,
) -> None:
    direct_prefix = f"{settings.s3_input_prefix.rstrip('/')}/{user_id}/direct/"
    for key in dict.fromkeys(candidate for candidate in keys if candidate and candidate.startswith(direct_prefix)):
        record = (await session.execute(
            select(TemporaryUpload).where(
                TemporaryUpload.object_key == key,
                TemporaryUpload.user_id == user_id,
            ).with_for_update()
        )).scalar_one_or_none()
        if (
            not record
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
