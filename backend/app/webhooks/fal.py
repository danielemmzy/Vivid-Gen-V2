"""fal.ai webhook handler logic: verify signature -> log to WebhookEvent for
idempotency+audit -> map payload -> update generation state -> enqueue the
finalize job -> return fast. Kept out of app/routers/ entirely per the
architecture plan ("separate webhook routing from webhook business
logic") — the router just calls `handle_fal_webhook`."""
from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import GenerationStatus
from app.core.logging import get_logger
from app.jobs.queue import enqueue_generation_finalize
from app.models.webhook_event import WebhookEvent
from app.monitoring.metrics import webhook_failed_total, webhook_received_total
from app.repository.generations import GenerationRepository
from app.services.generation.service import GenerationService

logger = get_logger(__name__)


class WebhookVerificationError(Exception):
    pass


def extract_provider_media_output(
    payload: dict,
    *,
    require_https: bool = False,
    expected_request_id: str | None = None,
) -> dict | None:
    """Extract one supported media URL from Fal's callback or result body."""
    if expected_request_id is not None:
        if not isinstance(payload, dict):
            return None
        response_id = payload.get("request_id", payload.get("requestId"))
        if response_id is not None and response_id != expected_request_id:
            return None
    data = payload.get("payload", payload)
    if not isinstance(data, dict):
        return None

    output = None
    if isinstance(data.get("images"), list) and data["images"]:
        output = data["images"][0]
    elif isinstance(data.get("video"), dict):
        output = data["video"]
    elif isinstance(data.get("video_url"), str):
        output = {"url": data["video_url"]}
    elif isinstance(data.get("audio"), dict):
        output = data["audio"]

    if not isinstance(output, dict):
        return None
    url = output.get("url")
    if not isinstance(url, str) or (require_https and not url.startswith("https://")):
        return None
    return {"url": url, "content_type": output.get("content_type")}


async def handle_fal_webhook(session: AsyncSession, payload: dict) -> dict:
    webhook_received_total.labels(provider="fal").inc()
    request_id = payload.get("request_id")
    if not request_id:
        webhook_failed_total.labels(provider="fal", reason="missing_request_id").inc()
        return {"ok": False, "ignored": True}

    # Idempotency: a durable record independent of Generation state, so a
    # replayed webhook is a no-op even if the Generation row is gone.
    from sqlalchemy import select
    event_row = (
        await session.execute(select(WebhookEvent).where(WebhookEvent.provider_event_id == request_id))
    ).scalar_one_or_none()
    if event_row and event_row.processed:
        return {"ok": True, "idempotent": True}
    if not event_row:
        event_row = WebhookEvent(
            id=uuid4().hex, provider="fal", provider_event_id=request_id,
            event_type=payload.get("status", "unknown"), payload=payload,
        )
        session.add(event_row)
        await session.flush()

    repo = GenerationRepository(session)
    row = await repo.get_by_provider_request_id_for_update(request_id)
    if not row:
        # Provider callbacks can precede the submitting worker's commit of
        # provider_request_id. Keep authenticated evidence pending for replay.
        event_row.processing_error = "awaiting_generation_correlation"
        await session.commit()
        return {"ok": True, "pending_correlation": True}

    if GenerationStatus(row.status).is_terminal:
        event_row.processed = True
        await session.commit()
        return {"ok": True, "idempotent": True}

    # Better Auth owns account lifecycle. If the auth row is gone, consume the
    # event for audit/reconciliation but never publish a new accessible output.
    from sqlalchemy import text
    owner_exists = await session.execute(
        text('SELECT 1 FROM auth."user" WHERE id = :user_id'), {"user_id": row.user_id}
    )
    if owner_exists.scalar_one_or_none() is None:
        row.metadata_json = {
            **(row.metadata_json or {}),
            "reconciliation": {
                **((row.metadata_json or {}).get("reconciliation") or {}),
                "status": "required",
                "reason": "account_deleted_before_callback",
            },
        }
        row.error_code = "ACCOUNT_DELETED_CALLBACK_IGNORED"
        event_row.processed = True
        await session.commit()
        return {"ok": True, "ignored": True}

    # Only an explicit provider cancellation outcome may release the
    # reservation. A user request, timeout, or generic error is not enough.
    payload_status = str(payload.get("status") or "").upper()
    payload_data = payload.get("payload") or {}
    provider_cancelled = payload_status in {"CANCELLED", "CANCELED"} or (
        isinstance(payload_data, dict) and payload_data.get("cancelled") is True
    )
    if provider_cancelled:
        settled = await GenerationService(session).confirm_provider_cancellation(
            row.id, reason="Provider confirmed cancellation"
        )
        event_row.processed = True
        await session.commit()
        return {"ok": True, "cancelled": True} if settled else {"ok": True, "idempotent": True}

    if payload.get("status") == "ERROR":
        # gap-closure: previously this always refunded immediately,
        # regardless of whether the failure was transient (worth retrying
        # against a fallback model) or permanent. handle_provider_error
        # classifies it and only refunds when no automatic retry is
        # appropriate — see services/generation/service.py and
        # orchestration/provider_errors.py.
        error_message = str(payload.get("error") or payload.get("payload"))[:2000]
        status_code = payload.get("payload", {}).get("status_code") if isinstance(payload.get("payload"), dict) else None
        generation_service = GenerationService(session)
        await generation_service.handle_provider_error(row, error_message=error_message, status_code=status_code)
        event_row.processed = True
        await session.commit()
        return {"ok": True}

    output = extract_provider_media_output(payload)
    if not output:
        event_row.processed = True
        event_row.processing_error = "no_recognized_media_output"
        await session.commit()
        webhook_failed_total.labels(provider="fal", reason="unrecognized_payload").inc()
        return {"ok": False, "error": "unrecognized_payload"}

    metadata = {
        **(row.metadata_json or {}),
        "provider_output_url": output["url"],
        "provider_content_type": output.get("content_type"),
    }
    # T06: a completion is authoritative even after a user asked to cancel —
    # the provider did the work and the normal charge path settles it. Record
    # the request as superseded instead of silently dropping it (or refunding
    # a job that actually ran).
    if GenerationStatus(row.status) == GenerationStatus.CANCELLATION_REQUESTED:
        cancellation = (row.metadata_json or {}).get("cancellation")
        if isinstance(cancellation, dict):
            metadata["cancellation"] = {
                **cancellation,
                "status": "superseded_by_completion",
                "superseded_at": datetime.now(UTC).isoformat(),
            }
    row.status = GenerationStatus.POSTPROCESSING
    row.metadata_json = metadata
    event_row.processed = True
    await session.commit()
    generation_id = row.id

    await enqueue_generation_finalize(generation_id)
    return {"ok": True, "queued": True}
