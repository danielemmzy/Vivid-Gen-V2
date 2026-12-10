from datetime import datetime

from app.models.generation import Generation
from app.schemas.generation import GenerationResponse
from app.services.storage.s3 import presign_download


def public_error_code(error_code: str | None) -> str | None:
    if error_code is None:
        return None
    if error_code == "PROVIDER_OUTCOME_UNKNOWN":
        return error_code
    return "GENERATION_FAILED"


def public_cancellation_resolution(generation: Generation) -> str | None:
    status = ((generation.metadata_json or {}).get("cancellation") or {}).get("provider_cancel_status")
    if status in {"accepted", "rejected", "unsupported"}:
        return status
    return None


def to_response(generation: Generation, *, include_output_url: bool = True) -> GenerationResponse:
    output_url = None
    if include_output_url and generation.output_s3_key:
        output_url = presign_download(generation.output_s3_key)
    return GenerationResponse(
        id=generation.id,
        status=generation.status,
        type=generation.type,
        model_id=generation.model_id,
        duration_seconds=generation.duration_seconds,
        resolution=generation.resolution,
        aspect_ratio=generation.aspect_ratio,
        title=generation.title,
        credits_reserved=generation.credits_reserved,
        credits_charged=generation.credits_charged,
        output_url=output_url,
        thumbnail_url=presign_download(generation.thumbnail_s3_key) if generation.thumbnail_s3_key else None,
        error_code=public_error_code(generation.error_code),
        cancellation_resolution=public_cancellation_resolution(generation),
        cancellation_status=((generation.metadata_json or {}).get("cancellation") or {}).get("status"),
        cancellation_under_review_at=(
            datetime.fromisoformat(((generation.metadata_json or {}).get("cancellation") or {}).get("under_review_at"))
            if ((generation.metadata_json or {}).get("cancellation") or {}).get("under_review_at") else None
        ),
        created_at=generation.created_at,
    )
