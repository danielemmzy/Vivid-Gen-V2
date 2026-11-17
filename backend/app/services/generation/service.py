"""The generation orchestrator. This replaces the original `_submit()`
function that lived inline in the router (pricing + DB write + credit
reservation + provider call + manual rollback/begin compensation all in one
45-line function) — the single highest-risk piece of code identified in the
architecture review, since a partial failure there could double-charge or
permanently strand a user's credits.

Two deliberate design choices vs. the original:

1. Two short transactions instead of one long one spanning a network call.
   The original held the DB session across the fal.ai HTTP submission.
   Under load that ties up a pooled DB connection for as long as the
   provider takes to respond — a slow/degraded provider then degrades
   your own DB connection pool too. Here: commit the reservation, THEN
   call the provider with no open transaction, THEN commit the outcome.
2. Every failure path refunds through the same method
   (`_fail_and_refund`), so "did we refund" is answered by reading one
   function, not by auditing every except-block in every route handler.
"""
import asyncio
from datetime import datetime, timezone
from decimal import Decimal
from math import ceil
from uuid import uuid4

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import GenerationAttemptStatus, GenerationStatus, GenerationType, ModerationVerdict, ProviderErrorClass
from app.core.exceptions import (
    ConcurrencyLimitExceededError,
    ContentModerationError,
    GenerationNotCancellableError,
    GenerationsDisabledError,
    InvalidGenerationParamsError,
    ProviderSubmissionError,
)
from app.core.logging import get_logger
from app.events.bus import dispatch
from app.events.generation import GenerationSubmissionFailed, GenerationSubmitted
from app.mappers.generation import to_response
from app.models.generation import Generation
from app.models.generation_attempt import GenerationAttempt
from app.orchestration.model_router import RoutingRequest, select_with_fallback
from app.orchestration.provider_errors import classify_error, classify_exception
from app.repository.generations import GenerationRepository
from app.schemas.generation import GenerationResponse
from app.services.credits.service import CreditService
from app.services.generation import pricing
from app.services.moderation.service import moderation_service
from app.services.providers.base import ProviderSubmission
from app.services.providers.fal.catalog import get_model
from app.services.providers.fal.mapper import build_arguments
from app.services.providers.registry import get_provider, provider_is_configured
from app.services.storage.s3 import presign_download
from app.core.config import settings

logger = get_logger(__name__)


def _model_specific_validation(
    model_id: str, generation_type: str, duration_seconds: int | None,
    resolution: str | None = None, aspect_ratio: str | None = None,
    *, has_image_input: bool = False, has_audio_input: bool = False,
) -> None:
    """Backward-compatible wrapper around the shared capability contract."""
    from app.services.generation.capabilities import validate_generation_request
    validate_generation_request(
        get_model(model_id), generation_type=generation_type,
        duration_seconds=duration_seconds, resolution=resolution,
        aspect_ratio=aspect_ratio, has_image_input=has_image_input,
        has_audio_input=has_audio_input,
    )


class GenerationService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.generations = GenerationRepository(session)
        self.credits = CreditService(session)

    @staticmethod
    def _approved_snapshot(row: Generation) -> dict:
        metadata = row.metadata_json or {}
        return metadata.get("approval_snapshot") or {}

    @classmethod
    def assert_credit_approval(cls, row: Generation, required_credits: int, *, approval_version: str | None = None) -> None:
        """Reject any integer reservation increase without renewed approval."""
        snapshot = cls._approved_snapshot(row)
        approved = int(snapshot.get("approved_credits", row.credits_reserved))
        version = snapshot.get("version")
        if approval_version is not None and version is not None and approval_version != version:
            raise InvalidGenerationParamsError("The generation approval is stale; request a new quote")
        if int(required_credits) > approved:
            raise InvalidGenerationParamsError(
                "The requested credit reservation exceeds the approved amount; renewed approval is required",
                details={"approved_credits": approved, "required_credits": int(required_credits)},
            )

    async def get_owned(self, generation_id: str, user_id: str) -> GenerationResponse:
        row = await self.generations.get_owned(generation_id, user_id)
        if not row:
            from app.core.exceptions import GenerationNotFoundError
            raise GenerationNotFoundError("Generation not found", details={"generation_id": generation_id})
        return to_response(row)

    async def list_for_user(
        self, user_id: str, *, limit: int = 50, offset: int = 0
    ) -> tuple[list[GenerationResponse], bool]:
        """One newest-first page plus an exact `has_more` flag.

        The repository is asked for one extra row instead of a second COUNT
        query: that keeps the page a single index scan while still telling the
        client whether an older page exists.
        """
        rows = await self.generations.list_for_user(user_id, limit=limit + 1, offset=offset)
        has_more = len(rows) > limit
        return [to_response(r) for r in rows[:limit]], has_more

    async def rename(self, generation_id: str, user_id: str, title: str) -> GenerationResponse:
        row = await self.generations.rename(generation_id, user_id, title)
        if not row:
            from app.core.exceptions import GenerationNotFoundError
            raise GenerationNotFoundError("Generation not found", details={"generation_id": generation_id})
        await self.session.commit()
        return to_response(row)

    async def _record_attempt(
        self, *, generation_id: str, production_id: str | None, production_task_id: str | None, user_id: str,
        provider: str | None, model_id: str | None, status: str, estimated_cost_usd: float | None = None,
        actual_cost_usd: float | None = None, failure_type: str | None = None, error: str | None = None,
    ) -> GenerationAttempt:
        """gap-closure (0007): GenerationAttempt — additive per-attempt
        audit history alongside `Generation.retry_count`/
        `attempted_model_ids` (unchanged, still the authoritative
        retry-loop counters — see module docstring's design note). One
        row per submission try, including fallback resubmissions."""
        from sqlalchemy import func, select
        latest_number = (
            await self.session.execute(
                select(func.coalesce(func.max(GenerationAttempt.attempt_number), 0)).where(
                    GenerationAttempt.generation_id == generation_id
                )
            )
        ).scalar_one()
        attempt = GenerationAttempt(
            id="gattempt_" + uuid4().hex, generation_id=generation_id, production_id=production_id,
            production_task_id=production_task_id, user_id=user_id, attempt_number=int(latest_number) + 1,
            provider=provider, model_id=model_id, status=status, estimated_cost_usd=estimated_cost_usd,
            actual_cost_usd=actual_cost_usd, failure_type=failure_type, error=error[:2000] if error else None,
        )
        if status != GenerationAttemptStatus.SUBMITTED:
            attempt.completed_at = datetime.now(timezone.utc)
        self.session.add(attempt)
        await self.session.flush()
        return attempt

    async def create(
        self,
        *,
        user_id: str,
        generation_type: str,
        model_id: str | None = None,
        quality_mode: str = "medium",
        prompt: str | None = None,
        input_s3_key: str | None = None,
        secondary_input_s3_key: str | None = None,
        duration_seconds: int | None = None,
        resolution: str | None = None,
        aspect_ratio: str | None = None,
        num_images: int = 1,
        target_language: str | None = None,
        idempotency_key: str | None = None,
        project_id: str | None = None,
        shot_id: str | None = None,
        production_id: str | None = None,
        character_id: str | None = None,
        reservation_safety_margin: float = 1.0,
    ) -> GenerationResponse:
        if not settings.generations_enabled:
            raise GenerationsDisabledError("Generation is temporarily disabled")

        if idempotency_key:
            existing = await self.generations.get_by_idempotency_key(user_id, idempotency_key)
            if existing:
                return to_response(existing)

        moderation = moderation_service.check_prompt(prompt)
        if moderation.verdict == ModerationVerdict.BLOCK:
            raise ContentModerationError("This request was rejected by content moderation", details={"reasons": moderation.reasons})

        # Credit-first: the plan decides which models are available, never the
        # monthly seconds allowance. Read it once for this request.
        from app.services.entitlements import (
            EntitlementDenied,
            capability_has_premium_models,
            enforce_generation_entitlement,
            get_user_entitlement,
            has_premium_model_access,
            require_model_access,
        )
        entitlement = await get_user_entitlement(self.session, user_id)
        entitled_premium = has_premium_model_access(entitlement)

        if model_id:
            model = get_model(model_id)
            if not model.get("enabled", True):
                raise InvalidGenerationParamsError(
                    f"Model {model_id} is disabled",
                    details={"model_id": model_id, "reason": "model_disabled"},
                )
            if model["type"] != generation_type:
                raise InvalidGenerationParamsError(
                    f"Model {model_id} does not support {generation_type}",
                    details={"model_id": model_id, "requested_type": generation_type},
                )
            await require_model_access(self.session, user_id, model)
            effective_provider = "fake" if settings.generation_provider == "fake" else model.get("provider", settings.generation_provider)
            if not provider_is_configured(effective_provider):
                raise InvalidGenerationParamsError(
                    f"Provider '{effective_provider}' is not configured",
                    details={"model_id": model_id, "provider": effective_provider, "reason": "provider_not_configured"},
                )
        else:
            model = await select_with_fallback(self.session, RoutingRequest(
                capability=generation_type, quality_mode=quality_mode,
                duration_seconds=duration_seconds,
                entitled_premium=entitled_premium,
            ), max_attempts=1)
            if not model:
                if not entitled_premium and capability_has_premium_models(generation_type):
                    raise EntitlementDenied(
                        f"{generation_type.replace('_', ' ')} on a premium model is included with the Creator and Studio plans.",
                        details={"plan_key": entitlement["plan_key"], "generation_type": generation_type, "required_plan": "creator", "upgrade_required": True},
                    )
                raise InvalidGenerationParamsError(
                    f"No configured model is available for {generation_type} at quality '{quality_mode}'",
                    details={"generation_type": generation_type, "quality_mode": quality_mode},
                )
            model = model[0]
            model_id = model["id"]
        if generation_type in (GenerationType.TEXT_TO_VIDEO, GenerationType.IMAGE_TO_VIDEO) and resolution is None:
            from app.services.generation.capabilities import get_capabilities
            supported = get_capabilities(model).get("resolutions", [])
            resolution = "720p" if "720p" in supported else (supported[0] if supported else None)
        _model_specific_validation(
            model_id, generation_type, duration_seconds, resolution, aspect_ratio,
            has_image_input=bool(input_s3_key) and generation_type in (GenerationType.IMAGE_TO_IMAGE, GenerationType.IMAGE_TO_VIDEO, GenerationType.AVATAR),
            has_audio_input=bool(secondary_input_s3_key) and generation_type in (GenerationType.AVATAR, GenerationType.AUDIO_REPLACE),
        )

        # Browser media metadata is useful for the pre-generation quote, but it
        # is user-controlled and cannot be trusted for credit reservations.
        # Verify duration from the private S3 object before reserving credits.
        if generation_type in (GenerationType.AVATAR, GenerationType.VIDEO_TRANSLATION, GenerationType.AUDIO_REPLACE):
            duration_key = secondary_input_s3_key if generation_type == GenerationType.AVATAR else input_s3_key
            if not duration_key:
                raise InvalidGenerationParamsError(
                    "A source audio/video asset is required to estimate duration safely",
                    details={"generation_type": generation_type, "reason": "duration_source_missing"},
                )
            try:
                from app.services.media.ffmpeg import probe_duration_seconds
                duration_url = await asyncio.to_thread(presign_download, duration_key)
                verified_duration = ceil(await probe_duration_seconds(duration_url))
            except Exception as exc:  # noqa: BLE001 - do not reserve using unverified client metadata
                raise InvalidGenerationParamsError(
                    "Vivid Gen could not verify the source media duration. Please re-upload the file and try again.",
                    details={"generation_type": generation_type, "reason": "duration_probe_failed"},
                ) from exc
            if verified_duration < 1 or verified_duration > 900:
                raise InvalidGenerationParamsError(
                    "Source media must be between 1 second and 15 minutes for this operation",
                    details={"verified_duration_seconds": verified_duration, "max_duration_seconds": 900},
                )
            if duration_seconds is not None and abs(int(duration_seconds) - verified_duration) > 2:
                raise InvalidGenerationParamsError(
                    "The source duration changed since the estimate. Refresh the estimate and try again.",
                    details={"estimated_duration_seconds": int(duration_seconds), "verified_duration_seconds": verified_duration},
                )
            duration_seconds = verified_duration

        if generation_type in (GenerationType.TEXT_TO_VIDEO, GenerationType.IMAGE_TO_VIDEO, GenerationType.VIDEO_TRANSLATION, GenerationType.AUDIO_REPLACE):
            await enforce_generation_entitlement(
                self.session, user_id, duration_seconds, model=model,
                enforce_plan_concurrency=production_id is None,
            )

        active_count = await self.generations.count_active_for_user(user_id)
        if active_count >= settings.max_concurrent_generations_per_user:
            raise ConcurrencyLimitExceededError(
                f"You have {active_count} generations already in progress",
                details={"limit": settings.max_concurrent_generations_per_user},
            )

        # Unknown-length media must not reserve as though it were a one-second
        # job. Use explicit conservative defaults until source duration is
        # supplied/probed; finalization reconciles against the rendered output.
        pricing_duration_seconds = duration_seconds
        if pricing_duration_seconds is None and generation_type == GenerationType.AVATAR:
            pricing_duration_seconds = settings.avatar_reservation_seconds
        elif pricing_duration_seconds is None and generation_type in (GenerationType.VIDEO_TRANSLATION, GenerationType.AUDIO_REPLACE):
            pricing_duration_seconds = settings.unknown_media_reservation_seconds
        reservation_cost_usd, credits = pricing.estimate_reservation(
            model, duration_seconds=pricing_duration_seconds, num_images=num_images,
            safety_margin=reservation_safety_margin,
        )
        provider_cost_estimate_usd = pricing.provider_cost_usd(
            model, duration_seconds=pricing_duration_seconds, num_images=num_images,
        )

        generation_id = "gen_" + uuid4().hex
        row = Generation(
            id=generation_id, user_id=user_id, type=generation_type, status=GenerationStatus.RESERVING_CREDITS,
            model_id=model_id, prompt=prompt, input_s3_key=input_s3_key, secondary_input_s3_key=secondary_input_s3_key,
            resolution=resolution, aspect_ratio=aspect_ratio, duration_seconds=duration_seconds,
            estimated_provider_cost_usd=Decimal(str(provider_cost_estimate_usd)), credits_reserved=credits,
            idempotency_key=idempotency_key, project_id=project_id, shot_id=shot_id, production_id=production_id, character_id=character_id,
            moderation_verdict=moderation.verdict,
        )
        self.generations.add(row)
        # The reservation ledger row carries a generation_id foreign key. The
        # ORM does not know that dependency, so without this flush SQLAlchemy
        # may insert the credit transaction first and fail the FK constraint.
        await self.session.flush()
        await self.credits.reserve(user_id, generation_id, credits, f"Reserved for {model['name']} ({generation_type})")
        try:
            await self.session.commit()  # transaction A ends here — no open transaction during the provider call below
        except IntegrityError:
            # Two concurrent requests with the same idempotency_key both
            # passed the check above before either committed — a genuine
            # race, not a bug in the check itself (the DB's unique index
            # on (user_id, idempotency_key) is the actual safety net, this
            # is just making losing that race return the winner's row
            # instead of a raw 500). Roll back this attempt entirely
            # (generation row + credit reservation both undone, same
            # transaction) and return whichever request won.
            await self.session.rollback()
            if idempotency_key:
                existing = await self.generations.get_by_idempotency_key(user_id, idempotency_key)
                if existing:
                    return to_response(existing)
            raise

        # Provider submission is deliberately asynchronous. The durable ARQ job
        # is the hand-off point between API traffic and external GPU/provider
        # capacity; the provider webhook remains the completion signal.
        row.status = GenerationStatus.QUEUED
        row.metadata_json = {
            **(row.metadata_json or {}),
            "num_images": num_images,
            "target_language": target_language,
            "quality_mode": quality_mode,
            "capabilities_snapshot": model.get("capabilities"),
            "pricing_snapshot": {
                "provider": model.get("provider"),
                "provider_model_id": model.get("provider_model_id"),
                "estimated_provider_cost_usd": float(provider_cost_estimate_usd),
                "estimated_reservation_cost_usd": float(reservation_cost_usd),
                "reservation_safety_margin": reservation_safety_margin,
                "cost_strategy": model.get("cost_strategy", "catalog_unit_price"),
                "cost_estimate_basis": model.get("cost_estimate_basis", "catalog price snapshot"),
                "modal_cost_rate_version": settings.modal_cost_rate_version if model.get("provider") == "modal" else None,
                "reservation_duration_seconds": pricing_duration_seconds,
            },
            "settings_snapshot": {
                "generation_type": generation_type,
                "prompt": prompt,
                "input_s3_key": input_s3_key,
                "secondary_input_s3_key": secondary_input_s3_key,
                "duration_seconds": duration_seconds,
                "resolution": resolution,
                "aspect_ratio": aspect_ratio,
                "num_images": num_images,
                "target_language": target_language,
                "quality_mode": quality_mode,
            },
            "model_snapshot": {
                "id": model.get("id"),
                "provider": model.get("provider"),
                "provider_model_id": model.get("provider_model_id"),
                "endpoint_version": model.get("endpoint_version"),
            },
            "approval_snapshot": {
                "version": uuid4().hex,
                "approved_credits": credits,
                "approved_provider_cost_usd": float(provider_cost_estimate_usd),
                "pricing_snapshot": {
                    "provider": model.get("provider"),
                    "provider_model_id": model.get("provider_model_id"),
                    "estimated_provider_cost_usd": float(provider_cost_estimate_usd),
                    "estimated_reservation_cost_usd": float(reservation_cost_usd),
                    "reservation_safety_margin": reservation_safety_margin,
                    "cost_strategy": model.get("cost_strategy", "catalog_unit_price"),
                    "cost_estimate_basis": model.get("cost_estimate_basis", "catalog price snapshot"),
                    "reservation_duration_seconds": pricing_duration_seconds,
                },
            },
        }
        await self.session.commit()
        try:
            from app.jobs.queue import enqueue_generation_submission
            await enqueue_generation_submission(generation_id)
        except Exception as exc:  # noqa: BLE001
            await self._fail_and_refund(
                generation_id, user_id, credits, "GENERATION_QUEUE_FAILED", str(exc),
            )
            raise ProviderSubmissionError(
                "Generation queue is temporarily unavailable",
                details={"generation_id": generation_id},
            ) from exc
        logger.info("generation_queued", generation_id=generation_id, type=generation_type, model=model_id, credits=credits)
        return to_response(row)

    async def submit_queued(self, generation_id: str) -> None:
        """Submit a reserved generation from the durable ARQ queue.

        The API transaction only reserves credits and creates the generation.
        Network/provider calls happen in a worker so slow Fal/Modal submissions
        cannot consume API event-loop capacity or hold database connections.
        """
        row = await self.generations.get_for_update(generation_id)
        if not row or row.status != GenerationStatus.QUEUED or row.provider_request_id:
            return
        if ((row.metadata_json or {}).get("cancellation") or {}).get("status") in {"requested", "unknown"}:
            # A cancellation request must not race the worker into a new
            # billable submission while the provider outcome is unresolved.
            return
        snapshot = row.metadata_json or {}
        model = {**get_model(row.model_id), **(snapshot.get("model_snapshot") or {})}
        model["id"] = row.model_id
        generation_type = row.type
        settings_snapshot = snapshot.get("settings_snapshot") or {}
        duration_seconds = settings_snapshot.get("duration_seconds", row.duration_seconds)
        duration_seconds = int(duration_seconds) if duration_seconds is not None else None
        resolution = settings_snapshot.get("resolution", row.resolution)
        aspect_ratio = settings_snapshot.get("aspect_ratio", row.aspect_ratio)
        num_images = int(settings_snapshot.get("num_images", snapshot.get("num_images", 1)))
        target_language = settings_snapshot.get("target_language", snapshot.get("target_language"))
        pricing_duration_seconds = duration_seconds
        if pricing_duration_seconds is None:
            pricing_duration_seconds = ((row.metadata_json or {}).get("pricing_snapshot") or {}).get("reservation_duration_seconds")

        prompt = row.prompt
        input_s3_key = row.input_s3_key
        secondary_input_s3_key = row.secondary_input_s3_key
        credits = int(row.credits_reserved)
        user_id = row.user_id
        await self.session.commit()

        # Retries are deliberately pinned to the approved model snapshot.
        # A replacement model requires a new customer quote and approval;
        # workers must never make that decision implicitly.
        attempted_model_ids = [row.model_id]
        current_model = model
        submission: ProviderSubmission | None = None
        last_error_message = ""

        production_task_id = None
        if row.shot_id:
            from app.orchestration import dag
            task = await dag.get_task_for_shot(self.session, row.shot_id)
            production_task_id = task.id if task else None

        for attempt in range(settings.max_generation_retry_attempts):
            attempt_cost_usd, _attempt_credits = pricing.estimate_reservation(
                current_model, duration_seconds=pricing_duration_seconds, num_images=num_images,
            )
            try:
                submission = await self._submit_to_provider(
                    model=current_model, generation_type=generation_type, prompt=prompt, input_s3_key=input_s3_key,
                    secondary_input_s3_key=secondary_input_s3_key, duration_seconds=duration_seconds,
                    resolution=resolution, aspect_ratio=aspect_ratio, num_images=num_images, target_language=target_language,
                )
                await self._record_attempt(
                    generation_id=generation_id, production_id=row.production_id, production_task_id=production_task_id,
                    user_id=user_id, provider=current_model.get("provider"), model_id=current_model["id"],
                    status=GenerationAttemptStatus.SUCCEEDED, estimated_cost_usd=float(attempt_cost_usd),
                )
                break
            except Exception as exc:  # noqa: BLE001 - classified below, not blindly swallowed
                last_error_message = str(exc)
                error_class = classify_exception(exc)
                is_last_attempt = attempt == settings.max_generation_retry_attempts - 1
                await self._record_attempt(
                    generation_id=generation_id, production_id=row.production_id, production_task_id=production_task_id,
                    user_id=user_id, provider=current_model.get("provider"), model_id=current_model["id"],
                    status=GenerationAttemptStatus.FAILED, failure_type=error_class, error=last_error_message,
                    estimated_cost_usd=float(attempt_cost_usd),
                )
                logger.warning(
                    "generation_submission_attempt_failed", generation_id=generation_id,
                    model_id=current_model["id"], attempt=attempt + 1, error_class=error_class, error=last_error_message,
                )
                if error_class != ProviderErrorClass.TRANSIENT or is_last_attempt:
                    if error_class == ProviderErrorClass.TRANSIENT:
                        await self._mark_submission_unknown(
                            generation_id, attempt + 1, attempted_model_ids, last_error_message,
                        )
                    else:
                        await self._fail_and_refund(
                            generation_id, user_id, credits, "PROVIDER_SUBMIT_FAILED", last_error_message,
                            retry_count=attempt + 1, attempted_model_ids=attempted_model_ids,
                        )
                    # gap-closure (0006): attach the generation_id to the
                    # exception itself so a caller like
                    # MovieService._submit_generation_for can still link
                    # the Shot to the (refunded) Generation for
                    # traceability, even though the call failed.
                    exc.generation_id = generation_id
                    raise
                # Keep current_model and all approved settings unchanged for
                # the bounded retry. If it also fails, the normal refund path
                # records the failure without silently changing cost/quality.

        assert submission is not None  # loop only exits via `break` (success) or `raise` (exhausted)

        assert submission is not None

        row = await self.generations.get_for_update(generation_id)
        if not row or row.status != GenerationStatus.QUEUED:
            return
        # Never rewrite the approved model or pricing snapshot after a retry.
        # The row was created with the customer-approved catalog entry.
        row.provider_request_id = submission.provider_request_id
        row.status = GenerationStatus.PROCESSING
        row.started_at = datetime.now(timezone.utc)
        row.retry_count = len(attempted_model_ids) - 1
        row.attempted_model_ids = attempted_model_ids
        await self.session.commit()
        dispatch(GenerationSubmitted.now(
            generation_id=generation_id, user_id=user_id, generation_type=generation_type,
            model_id=current_model["id"], credits_reserved=credits,
        ))
        logger.info(
            "generation_submitted", generation_id=generation_id, type=generation_type,
            model=current_model["id"], credits=credits, retry_count=row.retry_count,
        )

    async def handle_provider_error(self, row: Generation, *, error_message: str, status_code: int | None = None) -> None:
        """Called from the fal webhook handler (webhooks/fal.py) when a
        provider reports ERROR for a generation that already has a
        provider_request_id — i.e. an async failure, as opposed to the
        synchronous submission-time failures `create()` handles itself
        above. Same transient/permanent decision, applied after the fact:
        resubmit against the next fallback model, or refund. Caller
        (webhook handler) owns the transaction and commits afterward —
        this method only mutates `row` and calls CreditService, matching
        every other method's caller-commits convention in this file."""
        if GenerationStatus(row.status).is_terminal:
            # Duplicate/late provider callback for a generation that already
            # completed, failed, was refunded or was cancelled. Refunding or
            # re-dispatching here would double-charge or double-refund.
            logger.info("generation_provider_error_ignored_terminal", generation_id=row.id, status=row.status)
            return
        error_class = classify_error(error_message, status_code=status_code)
        # Close the current attempt with whatever cost telemetry the provider
        # supplied before a fallback is queued or credits are refunded. This
        # keeps failed paid calls visible in the attempt audit trail.
        from sqlalchemy import select
        latest_attempt = (
            await self.session.execute(
                select(GenerationAttempt).where(GenerationAttempt.generation_id == row.id)
                .order_by(GenerationAttempt.attempt_number.desc()).limit(1)
            )
        ).scalar_one_or_none()
        if latest_attempt and latest_attempt.model_id == row.model_id:
            metadata = row.metadata_json or {}
            runtime_cost = metadata.get("provider_runtime_cost_estimate_usd")
            latest_attempt.status = GenerationAttemptStatus.FAILED
            latest_attempt.error = error_message[:2000]
            latest_attempt.completed_at = datetime.now(timezone.utc)
            attempt_cost = runtime_cost if runtime_cost is not None else latest_attempt.estimated_cost_usd
            attempt_cost_source = metadata.get("provider_cost_source", "modal_runtime_estimate") if runtime_cost is not None else "catalog_estimate"
            if attempt_cost is not None:
                row.metadata_json = dict(row.metadata_json or {})
                latest_attempt.actual_cost_usd = attempt_cost
                latest_attempt.actual_cost_source = attempt_cost_source
                prior_failed_cost = float(metadata.get("failed_attempt_cost_estimate_usd_total", 0) or 0)
                failed_total = prior_failed_cost + float(attempt_cost)
                row.metadata_json["failed_attempt_cost_estimate_usd_total"] = round(failed_total, 8)
                row.metadata_json["failed_attempt_cost_sources"] = [
                    *(metadata.get("failed_attempt_cost_sources") or []),
                    {"model_id": row.model_id, "source": attempt_cost_source, "estimated_cost_usd": round(float(attempt_cost), 8)},
                ]
                row.actual_provider_cost_usd = round(failed_total, 8)
                row.actual_cost_source = attempt_cost_source if prior_failed_cost == 0 else "mixed_estimates"
            latest_attempt.response_metadata = {
                **(latest_attempt.response_metadata or {}),
                **{key: metadata[key] for key in ("runtime_seconds", "gpu_seconds", "model_load_seconds", "inference_seconds", "provider_runtime_cost_estimate_usd", "provider_cost_source", "modal_cost_rate_version") if key in metadata},
            }
            # Do not let the failed provider's cost telemetry be attributed to
            # a later fallback provider's output. The failed attempt retains it.
            row.metadata_json = dict(row.metadata_json or {})
            for key in ("runtime_seconds", "gpu_seconds", "model_load_seconds", "inference_seconds", "provider_runtime_cost_estimate_usd", "provider_cost_source", "modal_cost_rate_version"):
                row.metadata_json.pop(key, None)
        attempted = list(row.attempted_model_ids or [row.model_id])
        cancellation_requested = ((row.metadata_json or {}).get("cancellation") or {}).get("status") in {"requested", "unknown"}
        can_retry = (
            error_class == ProviderErrorClass.TRANSIENT
            and row.retry_count < settings.max_generation_retry_attempts - 1
            and not cancellation_requested
        )

        production_task_id = None
        if row.shot_id:
            from app.orchestration import dag
            task = await dag.get_task_for_shot(self.session, row.shot_id)
            production_task_id = task.id if task else None

        if can_retry:
            # Retry only the exact model/version/settings already approved.
            # Choosing an alternative requires a fresh quote and approval.
            pinned_model = {**get_model(row.model_id), **((row.metadata_json or {}).get("model_snapshot") or {})}
            pinned_model["id"] = row.model_id
            retry_settings = (row.metadata_json or {}).get("settings_snapshot") or {}
            try:
                submission = await self._submit_to_provider(
                    model=pinned_model, generation_type=row.type, prompt=row.prompt,
                    input_s3_key=row.input_s3_key, secondary_input_s3_key=row.secondary_input_s3_key,
                    duration_seconds=float(retry_settings.get("duration_seconds", row.duration_seconds)) if retry_settings.get("duration_seconds", row.duration_seconds) is not None else None,
                    resolution=retry_settings.get("resolution", row.resolution),
                    aspect_ratio=retry_settings.get("aspect_ratio", row.aspect_ratio),
                    num_images=int(retry_settings.get("num_images", 1)),
                    target_language=retry_settings.get("target_language"),
                )
            except Exception as exc:  # noqa: BLE001 - the fallback attempt itself failed; fall through to refund
                logger.warning("generation_pinned_resubmit_failed", generation_id=row.id, model_id=pinned_model["id"], error=str(exc))
                await self._record_attempt(
                    generation_id=row.id, production_id=row.production_id, production_task_id=production_task_id,
                    user_id=row.user_id, provider=pinned_model.get("provider"), model_id=pinned_model["id"],
                    status=GenerationAttemptStatus.FAILED, failure_type=ProviderErrorClass.TRANSIENT, error=str(exc),
                )
                await self._mark_provider_outcome_unknown(row, str(exc))
                return
            else:
                row.provider_request_id = submission.provider_request_id
                row.retry_count += 1
                row.attempted_model_ids = attempted
                row.status = GenerationStatus.PROCESSING
                row.error_code = None
                row.error_message = None
                await self._record_attempt(
                    generation_id=row.id, production_id=row.production_id, production_task_id=production_task_id,
                    user_id=row.user_id, provider=pinned_model.get("provider"), model_id=pinned_model["id"],
                    status=GenerationAttemptStatus.SUCCEEDED,
                    estimated_cost_usd=float(row.estimated_provider_cost_usd or 0),
                )
                logger.warning(
                    "generation_pinned_resubmitted", generation_id=row.id,
                    model_id=pinned_model["id"], retry_count=row.retry_count,
                )
                return

        # No transient retry available (permanent error, retries exhausted,
        # or the pinned retry itself raised) — refund, same
        # end-state as the pre-audit code, but now the reason is recorded.
        refund_amount = max(0, int(row.credits_reserved) - int(row.credits_charged or 0))
        await self.credits.refund(row.user_id, row.id, refund_amount, f"Refund: provider error ({error_class})")
        row.status = GenerationStatus.REFUNDED
        row.error_code = "FAL_GENERATION_FAILED" if not can_retry and error_class == ProviderErrorClass.PERMANENT else "FAL_GENERATION_FAILED_RETRIES_EXHAUSTED"
        row.error_message = error_message[:2000]
        row.failed_at = datetime.now(timezone.utc)
        if row.production_id:
            from app.services.production.budget_service import ProductionBudgetService
            await ProductionBudgetService(self.session).record_refund(row.production_id, generation_id=row.id, amount=refund_amount)
        dispatch(GenerationSubmissionFailed.now(
            generation_id=row.id, user_id=row.user_id, error_code=row.error_code, credits_refunded=refund_amount,
        ))
        logger.warning("generation_failed_after_retries", generation_id=row.id, error_class=error_class, retry_count=row.retry_count)

    async def _mark_submission_unknown(self, generation_id: str, retry_count: int, attempted_model_ids: list[str], error: str) -> None:
        await self.session.rollback()
        row = await self.generations.get_for_update(generation_id)
        if not row or GenerationStatus(row.status).is_terminal:
            return
        row.status = GenerationStatus.PROCESSING
        row.error_code = "PROVIDER_OUTCOME_UNKNOWN"
        row.error_message = error[:2000]
        row.retry_count = retry_count
        row.attempted_model_ids = attempted_model_ids
        row.metadata_json = {
            **(row.metadata_json or {}),
            "reconciliation": {
                "status": "required",
                "reason": "submission_response_unknown",
                "attempt_id": f"{row.id}:attempt:{retry_count}",
                "last_error": error[:2000],
            },
        }
        await self.session.commit()

    async def _mark_provider_outcome_unknown(self, row: Generation, error: str) -> None:
        row.status = GenerationStatus.PROCESSING
        row.error_code = "PROVIDER_OUTCOME_UNKNOWN"
        row.error_message = error[:2000]
        row.metadata_json = {
            **(row.metadata_json or {}),
            "reconciliation": {
                "status": "required",
                "reason": "retry_submission_response_unknown",
                "attempt_id": f"{row.id}:retry:{int(row.retry_count) + 1}",
                "last_error": error[:2000],
            },
        }

    async def confirm_provider_cancellation(self, generation_id: str, *, reason: str = "Provider confirmed cancellation") -> None:
        """Settle a cancellation only after an explicit provider outcome.

        A user request, timeout, or unknown network result is not evidence that
        provider work stopped. This method is intentionally only called by a
        cancellation-confirmed webhook and is idempotent on terminal rows.
        """
        row = await self.generations.get_for_update(generation_id)
        if not row or GenerationStatus(row.status).is_terminal:
            return
        refund_amount = max(0, int(row.credits_reserved) - int(row.credits_charged or 0))
        await self.credits.refund(row.user_id, row.id, refund_amount, reason)
        row.status = GenerationStatus.CANCELLED
        row.error_code = "CANCELLED_BY_PROVIDER"
        row.error_message = reason[:2000]
        row.failed_at = datetime.now(timezone.utc)
        row.metadata_json = {
            **(row.metadata_json or {}),
            "cancellation": {
                **((row.metadata_json or {}).get("cancellation") or {}),
                "status": "confirmed",
                "confirmed_at": datetime.now(timezone.utc).isoformat(),
                "reason": reason,
            },
        }
        await self.session.commit()

    async def cancel(self, generation_id: str, user_id: str) -> GenerationResponse:
        """Record a cancellation request without guessing provider outcome.

        No provider adapter currently exposes a verified cancellation API, so
        credits remain reserved until a provider-confirmed cancellation or a
        normal terminal callback reaches the established settlement path.
        """
        from app.core.exceptions import GenerationNotFoundError

        row = await self.generations.get_for_update(generation_id)
        if not row or row.user_id != user_id:
            raise GenerationNotFoundError("Generation not found", details={"generation_id": generation_id})
        if GenerationStatus(row.status).is_terminal:
            raise GenerationNotCancellableError(
                "This generation has already finished and can no longer be cancelled",
                details={"generation_id": generation_id, "status": row.status},
            )
        row.metadata_json = {
            **(row.metadata_json or {}),
            "cancellation": {
                **((row.metadata_json or {}).get("cancellation") or {}),
                "status": "requested",
                "requested_at": datetime.now(timezone.utc).isoformat(),
                "requested_by": user_id,
            },
        }
        row.error_code = "CANCELLATION_REQUESTED"
        await self.session.commit()
        logger.info("generation_cancellation_requested", generation_id=generation_id, user_id=user_id)
        return to_response(row)

    async def _submit_to_provider(
        self, *, model: dict, generation_type: str, prompt: str | None, input_s3_key: str | None,
        secondary_input_s3_key: str | None, duration_seconds: int | None, resolution: str | None,
        aspect_ratio: str | None, num_images: int, target_language: str | None,
    ) -> ProviderSubmission:
        # Per-model provider routing (V2 Phase 2) — each catalog entry now
        # names its own provider (fal, modal, ...). `GENERATION_PROVIDER`
        # stays a blanket override, not just a per-model fallback: when
        # it's explicitly set to "fake" (local dev/testing — see
        # providers/fake/client.py), that always wins over whatever the
        # model says, otherwise every catalog entry saying "fal" would
        # silently defeat fake-mode testing. Outside of "fake", the
        # model's own provider is used, falling back to the global
        # setting only for a model with no provider set at all.
        provider_name = "fake" if settings.generation_provider == "fake" else (model.get("provider") or settings.generation_provider)
        provider = get_provider(provider_name)
        provider_model_id, _args = build_arguments(
            model["id"], generation_type, prompt=prompt,
            input_url=presign_download(input_s3_key) if input_s3_key else None,
            secondary_input_url=presign_download(secondary_input_s3_key) if secondary_input_s3_key else None,
            duration_seconds=duration_seconds, resolution=resolution, aspect_ratio=aspect_ratio,
            num_images=num_images, target_language=target_language, model_override=model,
        )
        image_url = presign_download(input_s3_key) if input_s3_key else None
        audio_url = presign_download(secondary_input_s3_key) if secondary_input_s3_key else None

        if generation_type == GenerationType.TEXT_TO_IMAGE:
            return await provider.submit_text_to_image(provider_model_id, prompt, **_args)
        if generation_type == GenerationType.IMAGE_TO_IMAGE:
            return await provider.submit_image_to_image(provider_model_id, prompt, image_url, **_args)
        if generation_type == GenerationType.TEXT_TO_VIDEO:
            return await provider.submit_text_to_video(provider_model_id, prompt, **_args)
        if generation_type == GenerationType.IMAGE_TO_VIDEO:
            return await provider.submit_image_to_video(provider_model_id, prompt, image_url, **_args)
        if generation_type == GenerationType.AVATAR:
            return await provider.submit_avatar(provider_model_id, image_url, audio_url)
        if generation_type == GenerationType.VIDEO_TRANSLATION:
            return await provider.submit_video_translation(provider_model_id, image_url, target_language or "en")
        if generation_type == GenerationType.AUDIO_REPLACE:
            return await provider.submit_audio_replace(provider_model_id, image_url, audio_url)
        raise InvalidGenerationParamsError(f"Unsupported generation type: {generation_type}")

    async def _fail_and_refund(
        self, generation_id: str, user_id: str, credits: int, error_code: str, error_message: str,
        *, retry_count: int | None = None, attempted_model_ids: list[str] | None = None,
    ) -> None:
        await self.session.rollback()
        row = await self.generations.get_for_update(generation_id)
        if not row or GenerationStatus(row.status).is_terminal:
            return
        await self.credits.refund(user_id, generation_id, credits, f"Refund: {error_code}")
        row.status = GenerationStatus.REFUNDED
        row.error_code = error_code
        row.error_message = error_message[:2000]
        row.failed_at = datetime.now(timezone.utc)
        # retry bookkeeping must be set here, after the rollback above,
        # not by the caller beforehand — an uncommitted assignment made
        # before this method's own rollback() would otherwise be lost.
        if retry_count is not None:
            row.retry_count = retry_count
        if attempted_model_ids is not None:
            row.attempted_model_ids = attempted_model_ids
        await self.session.commit()
        if row.production_id:
            from app.services.production.budget_service import ProductionBudgetService
            await ProductionBudgetService(self.session).record_refund(row.production_id, generation_id=row.id, amount=credits)
        dispatch(GenerationSubmissionFailed.now(
            generation_id=generation_id, user_id=user_id, error_code=error_code, credits_refunded=credits,
        ))
        logger.warning("generation_submission_failed", generation_id=generation_id, error_code=error_code)
