"""Send a persisted cancellation request to providers that support it."""
from datetime import UTC, datetime

from fal_client.client import FalClientHTTPError

from app.core.constants import GenerationStatus
from app.core.database import system_session
from app.models.generation import Generation
from app.repository.generations import GenerationRepository
from app.services.providers.fal.client import FalProvider


def _with_cancel_status(row: Generation, status: str, *, reason: str | None = None) -> None:
    metadata = dict(row.metadata_json or {})
    cancellation = dict(metadata.get("cancellation") or {})
    cancellation["provider_cancel_status"] = status
    cancellation["provider_cancel_updated_at"] = datetime.now(UTC).isoformat()
    if reason:
        cancellation["provider_cancel_reason"] = reason
    metadata["cancellation"] = cancellation
    row.metadata_json = metadata


async def cancel_generation_provider(ctx, generation_id: str) -> None:
    """Request cancellation, but leave financial settlement to the callback.

    A committed 'requesting' marker may already have reached the provider.
    Redis delivery identity is not provider-effect idempotency: uncertain
    requests go to observation/review, never a blind second remote send.
    """
    async with system_session() as session:
        row = await GenerationRepository(session).get_for_update(generation_id)
        if (
            not row
            or GenerationStatus(row.status) != GenerationStatus.CANCELLATION_REQUESTED
            or not row.provider_request_id
        ):
            return

        cancellation = (row.metadata_json or {}).get("cancellation") or {}
        if cancellation.get("provider_cancel_status") in {"accepted", "rejected", "unsupported"}:
            return
        if cancellation.get("provider_cancel_status") in {"requesting", "unknown"}:
            _with_cancel_status(row, "unknown", reason="provider_cancellation_outcome_unknown")
            await session.commit()
            await _queue_cancel_review(generation_id)
            return

        model_snapshot = (row.metadata_json or {}).get("model_snapshot") or {}
        provider_name = model_snapshot.get("provider")
        provider_model_id = model_snapshot.get("provider_model_id")
        if provider_name != "fal" or not provider_model_id:
            _with_cancel_status(row, "unsupported", reason="provider_cancellation_unavailable")
            await session.commit()
            return

        request_id = row.provider_request_id
        _with_cancel_status(row, "requesting")
        await session.commit()

        try:
            await FalProvider().cancel(provider_model_id, request_id)
        except FalClientHTTPError as exc:
            # 408 and 429 may be returned after the request was accepted or
            # may represent transient infrastructure. Preserve uncertainty.
            if 400 <= exc.status_code < 500 and exc.status_code not in {408, 429}:
                # A definitive rejection (for example, work is already too
                # far along) still leaves financial settlement to the callback.
                await _record_cancel_outcome(generation_id, request_id, provider_model_id,
                    "rejected", reason="provider_rejected_cancellation")
                return
            await _record_cancel_outcome(generation_id, request_id, provider_model_id,
                "unknown", reason="provider_cancellation_outcome_unknown")
            await _queue_cancel_review(generation_id)
            raise
        except Exception:
            await _record_cancel_outcome(generation_id, request_id, provider_model_id,
                "unknown", reason="provider_cancellation_outcome_unknown")
            await _queue_cancel_review(generation_id)
            raise

        await _record_cancel_outcome(generation_id, request_id, provider_model_id, "accepted")


async def _record_cancel_outcome(
    generation_id: str, request_id: str, model_id: str, status: str, *, reason: str | None = None,
) -> None:
    # Re-enter the actual system-role transaction after the pre-I/O commit.
    # Never mark a newer provider request using an older call's response.
    async with system_session() as session:
        row = await GenerationRepository(session).get_for_update(generation_id)
        if (row and row.status == GenerationStatus.CANCELLATION_REQUESTED
            and row.provider_request_id == request_id
            and ((row.metadata_json or {}).get("model_snapshot") or {}).get("provider_model_id") == model_id):
            _with_cancel_status(row, status, reason=reason)
            await session.commit()


async def _queue_cancel_review(generation_id: str) -> None:
    from app.scheduler.tasks import _queue_unresolved_cancellation_review

    await _queue_unresolved_cancellation_review(generation_id, force=True)
