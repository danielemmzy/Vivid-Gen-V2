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
import hashlib
import json
from collections.abc import Callable
from datetime import UTC, datetime, timezone
from decimal import Decimal
from math import ceil
from uuid import uuid4

import httpx
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.constants import (
    GenerationAttemptStatus,
    GenerationStatus,
    GenerationType,
    ModerationVerdict,
    ProviderErrorClass,
)
from app.core.exceptions import (
    ConcurrencyLimitExceededError,
    ContentModerationError,
    GenerationNotCancellableError,
    GenerationNotFoundError,
    GenerationResultUnavailableError,
    GenerationsDisabledError,
    IdempotencyConflictError,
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
from app.schemas.generation import GenerationDownloadResponse, GenerationResponse
from app.services.credits.service import CreditService
from app.services.generation import pricing
from app.services.generation.submission_claim import (
    acquire_submission_claim,
    claim_is_active,
    release_submission_claim,
)
from app.services.moderation.service import moderation_service
from app.services.providers.base import ProviderSubmission
from app.services.providers.fal.catalog import get_model
from app.services.providers.fal.mapper import build_arguments
from app.services.providers.registry import get_provider, provider_is_configured
from app.services.storage.s3 import presign_attachment_download, presign_download

logger = get_logger(__name__)

# T05: version of the quote/approval contract written into every generation.
# A stored approval with a different version is a stale quote and must not be
# submitted — the approval has to be re-issued against the current contract.
CREDIT_APPROVAL_VERSION = "v1"


def _settings_fingerprint(settings_snapshot: dict) -> str:
    """Stable fingerprint of the approved non-price settings.

    The snapshot itself is the record; the fingerprint lets a later audit
    answer "are these still the settings that were approved?" without diffing
    free-form JSON.
    """
    encoded = json.dumps(settings_snapshot, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _pinned_model(row) -> dict:
    """The catalog entry pinned at approval time, not the current catalog.

    The endpoint/provider recorded in the model snapshot wins over a later
    catalog edit, so a retry or worker restart can never submit the same model
    id against a different provider endpoint or provider (T05 acceptance: no
    silent model/settings/provider change). Rows without a snapshot fall back
    to the current catalog entry, which is all that is knowable for them.
    """
    model = dict(get_model(row.model_id))
    snapshot = (row.metadata_json or {}).get("model_snapshot")
    if isinstance(snapshot, dict):
        if snapshot.get("provider_model_id"):
            model["provider_model_id"] = snapshot["provider_model_id"]
        if snapshot.get("provider"):
            model["provider"] = snapshot["provider"]
    return model


def _submission_outcome_is_unknown(exc: Exception) -> bool:
    """True when the provider may have accepted a submission we cannot prove.

    A timeout or a dropped connection after the request was written is
    ambiguous: the job may be running and billable. Retrying in that state can
    pay for and run the same generation twice, so these are held for
    reconciliation instead of retried. A connection failure raised before the
    request is written (`httpx.ConnectError`) is not ambiguous and keeps the
    ordinary retry path.
    """
    if getattr(exc, "outcome_unknown", False):
        return True
    current: BaseException | None = exc
    while current is not None:
        # A connection that failed before it was established cannot have
        # delivered the submission. This is the only transport error safe to
        # pass to the ordinary transient retry policy.
        if isinstance(current, httpx.ConnectError):
            return False
        status_code = getattr(current, "status_code", None) or getattr(current, "http_status", None)
        if isinstance(
            current,
            (TimeoutError, httpx.TimeoutException, httpx.RemoteProtocolError, httpx.TransportError),
        ) or (isinstance(status_code, int) and status_code >= 500):
            return True
        current = current.__cause__
    return False


def _model_specific_validation(
    model_id: str,
    generation_type: str,
    duration_seconds: int | None,
    resolution: str | None = None,
    aspect_ratio: str | None = None,
    *,
    has_image_input: bool = False,
    has_audio_input: bool = False,
) -> None:
    """Backward-compatible wrapper around the shared capability contract."""
    from app.services.generation.capabilities import validate_generation_request

    validate_generation_request(
        get_model(model_id),
        generation_type=generation_type,
        duration_seconds=duration_seconds,
        resolution=resolution,
        aspect_ratio=aspect_ratio,
        has_image_input=has_image_input,
        has_audio_input=has_audio_input,
    )


class GenerationService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.generations = GenerationRepository(session)
        self.credits = CreditService(session)

    async def settle_reconciliation_failure(
        self,
        generation_id: str,
        *,
        error_code: str,
        expected_status: str,
        expected_provider_request_id: str | None = None,
        provider_outcome: str | None = None,
    ) -> bool:
        """Refund only against freshly locked generation, attempt and ledger state.

        The caller supplies the state observed before provider I/O. Those values
        are compare conditions, never settlement amounts or authority. The
        generation row, latest attempt, reservation, credit ledger, production
        budget and refund state are checked inside this transaction.
        """
        row = await self.generations.get_for_update(generation_id)
        if not row or row.status != expected_status or row.credits_charged:
            return False
        metadata = row.metadata_json or {}
        reconciliation = metadata.get("reconciliation") or {}
        if reconciliation.get("status") == "required":
            return False

        from sqlalchemy import select

        from app.models.generation_attempt import GenerationAttempt

        latest_attempt = (
            await self.session.execute(
                select(GenerationAttempt)
                .where(GenerationAttempt.generation_id == row.id)
                .order_by(GenerationAttempt.attempt_number.desc())
                .limit(1)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()

        if expected_status == GenerationStatus.RESERVING_CREDITS:
            if row.provider_request_id is not None:
                return False
            dispatch_intent = metadata.get("dispatch_intent") or {}
            if dispatch_intent.get("status") in {"possibly_sent", "admitted", "outcome_unknown"}:
                return False
            if latest_attempt and (
                latest_attempt.status != GenerationAttemptStatus.FAILED
                or (latest_attempt.response_metadata or {}).get("provider_request_id")
            ):
                return False
        elif expected_status == GenerationStatus.PROCESSING:
            if (
                provider_outcome != "provider_terminal_failure"
                or not expected_provider_request_id
                or row.provider_request_id != expected_provider_request_id
                or (
                    (metadata.get("dispatch_intent") or {}).get("provider_request_id")
                    not in (
                        None,
                        expected_provider_request_id,
                    )
                )
                or not latest_attempt
                or latest_attempt.model_id != row.model_id
                or latest_attempt.status != GenerationAttemptStatus.SUCCEEDED
                or (latest_attempt.response_metadata or {}).get("provider_request_id")
                != expected_provider_request_id
                or (metadata.get("model_snapshot") or {}).get("provider") != "fal"
            ):
                return False
        else:
            return False

        reservation = await self.credits.repo.get_reservation_for_generation(
            row.id,
            row.user_id,
            for_update=True,
        )
        if (
            reservation is None
            or reservation.amount >= 0
            or abs(int(reservation.amount)) != int(row.credits_reserved)
            or int(row.credits_reserved) <= 0
        ):
            return False
        amount = abs(int(reservation.amount))
        if await self.credits.repo.get_refund_for_generation(row.id, row.user_id):
            return False

        await self.credits.refund(
            row.user_id,
            row.id,
            amount,
            f"Reconciliation refund: {error_code}",
        )
        if row.production_id:
            from app.services.production.budget_service import ProductionBudgetService

            await ProductionBudgetService(self.session).record_refund(
                row.production_id,
                generation_id=row.id,
                amount=amount,
            )
        row.status = GenerationStatus.REFUNDED
        row.error_code = error_code
        row.failed_at = datetime.now(UTC)
        if row.shot_id and row.project_id:
            row.metadata_json = {
                **metadata,
                "production_progression": {
                    "status": "pending",
                    "outcome": "failed",
                    "shot_id": row.shot_id,
                },
            }
        return True

    @staticmethod
    def assert_credit_approval(
        row: Generation,
        requested_credits: int,
        *,
        approval_version: str | None = None,
    ) -> None:
        """Refuse a submission that is not covered by the recorded approval.

        Every integer-credit increase — including a single credit — needs a new
        approval, so this raises rather than adjusting the reservation. A
        missing approval, an approval from a different quote contract, or an
        approval for a different model all fail closed: the caller must pause
        the generation and re-quote, never submit at an unapproved price.
        """
        metadata = row.metadata_json or {}
        approval = metadata.get("approval_snapshot")
        if not isinstance(approval, dict):
            raise InvalidGenerationParamsError(
                "This generation has no recorded credit approval and cannot be submitted",
                details={"generation_id": row.id, "reason": "approval_missing"},
            )
        approved = approval.get("approved_credits")
        if not isinstance(approved, int) or isinstance(approved, bool):
            raise InvalidGenerationParamsError(
                "The recorded credit approval is not usable and must be re-issued",
                details={"generation_id": row.id, "reason": "approval_invalid"},
            )
        if approval_version is not None and approval.get("version") != approval_version:
            raise InvalidGenerationParamsError(
                "The approved quote is stale. Refresh the estimate and approve it again.",
                details={
                    "generation_id": row.id,
                    "reason": "approval_stale",
                    "approved_version": approval.get("version"),
                    "current_version": approval_version,
                },
            )
        if int(requested_credits) > approved:
            raise InvalidGenerationParamsError(
                f"This request needs {requested_credits} credits but only {approved} were approved",
                details={
                    "generation_id": row.id,
                    "reason": "approval_exceeded",
                    "approved_credits": approved,
                    "requested_credits": int(requested_credits),
                },
            )
        approved_model_id = approval.get("approved_model_id")
        if approved_model_id and approved_model_id != row.model_id:
            raise InvalidGenerationParamsError(
                "The approved model no longer matches this generation and must be approved again",
                details={
                    "generation_id": row.id,
                    "reason": "approved_model_changed",
                    "approved_model_id": approved_model_id,
                    "model_id": row.model_id,
                },
            )

    async def get_owned(self, generation_id: str, user_id: str) -> GenerationResponse:
        row = await self.generations.get_owned(generation_id, user_id)
        if not row:
            raise GenerationNotFoundError(
                "Generation not found", details={"generation_id": generation_id}
            )
        return to_response(row)

    async def get_download_url(
        self, generation_id: str, user_id: str
    ) -> GenerationDownloadResponse:
        row = await self.generations.get_owned(generation_id, user_id)
        if not row:
            raise GenerationNotFoundError(
                "Generation not found", details={"generation_id": generation_id}
            )
        if row.status != GenerationStatus.COMPLETED or not row.output_s3_key:
            raise GenerationResultUnavailableError(
                "A downloadable file is available after the generation has completed.",
                details={"generation_id": generation_id},
            )

        key_suffix = row.output_s3_key.rsplit(".", 1)[-1].lower()
        extension = f".{key_suffix}" if key_suffix in {"mp4", "png"} else ""
        safe_id = "".join(char if char.isalnum() or char in "-_" else "_" for char in row.id)[:80]
        filename = f"vivid-{safe_id}{extension}"
        return GenerationDownloadResponse(
            url=presign_attachment_download(row.output_s3_key, filename),
            expires_in=300,
        )

    async def list_for_user(
        self,
        user_id: str,
        *,
        limit: int = 50,
        offset: int | None = 0,
        cursor: str | None = None,
        query: str | None = None,
        generation_type: str | None = None,
        status: str = "all",
    ) -> tuple[list[GenerationResponse], bool, str | None]:
        from app.services.generation.cursor import (
            decode_generation_cursor,
            encode_generation_cursor,
        )

        cursor_after = None
        if cursor is not None:
            cursor_after = decode_generation_cursor(
                cursor,
                query=query,
                generation_type=generation_type,
                status=status,
            )
        # Fetch one extra row to distinguish a full page from the last page
        # without a second COUNT query.
        rows = await self.generations.list_for_user(
            user_id,
            limit=limit + 1,
            offset=None if cursor_after is not None else offset,
            cursor_after=cursor_after,
            query=query,
            generation_type=generation_type,
            status=status,
        )
        has_more = len(rows) > limit
        page = rows[:limit]
        next_cursor = None
        if has_more and page:
            last = page[-1]
            next_cursor = encode_generation_cursor(
                created_at=last.created_at,
                generation_id=last.id,
                query=query,
                generation_type=generation_type,
                status=status,
            )
        return [to_response(row) for row in page], has_more, next_cursor

    async def rename(self, generation_id: str, user_id: str, title: str) -> GenerationResponse:
        row = await self.generations.rename(generation_id, user_id, title)
        if not row:
            from app.core.exceptions import GenerationNotFoundError

            raise GenerationNotFoundError(
                "Generation not found", details={"generation_id": generation_id}
            )
        await self.session.commit()
        return to_response(row)

    async def _record_attempt(
        self,
        *,
        generation_id: str,
        production_id: str | None,
        production_task_id: str | None,
        user_id: str,
        provider: str | None,
        model_id: str | None,
        status: str,
        estimated_cost_usd: float | None = None,
        actual_cost_usd: float | None = None,
        failure_type: str | None = None,
        error: str | None = None,
        response_metadata: dict | None = None,
    ) -> GenerationAttempt:
        """gap-closure (0007): GenerationAttempt — additive per-attempt
        audit history alongside `Generation.retry_count`/
        `attempted_model_ids` (unchanged, still the authoritative
        retry-loop counters — see module docstring's design note). One
        row per submission try, including fallback resubmissions."""
        from sqlalchemy import func, select

        count = (
            await self.session.execute(
                select(func.count(GenerationAttempt.id)).where(
                    GenerationAttempt.generation_id == generation_id
                )
            )
        ).scalar_one()
        attempt = GenerationAttempt(
            id="gattempt_" + uuid4().hex,
            generation_id=generation_id,
            production_id=production_id,
            production_task_id=production_task_id,
            user_id=user_id,
            attempt_number=count + 1,
            provider=provider,
            model_id=model_id,
            status=status,
            estimated_cost_usd=estimated_cost_usd,
            actual_cost_usd=actual_cost_usd,
            failure_type=failure_type,
            error=error[:2000] if error else None,
            response_metadata=response_metadata,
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
        generation_id: str | None = None,
        after_create_flush: Callable[[str], None] | None = None,
        project_id: str | None = None,
        shot_id: str | None = None,
        production_id: str | None = None,
        character_id: str | None = None,
        reservation_safety_margin: float = 1.0,
    ) -> GenerationResponse:
        if num_images != 1:
            raise InvalidGenerationParamsError(
                "Multiple image outputs are not available until Vivid can persist and settle every output",
                details={"code": "MULTI_OUTPUT_UNAVAILABLE", "supported_num_images": 1},
            )
        if production_id is not None:
            # Direct service callers must obey the same quote policy as
            # project/production routes. Place this before idempotency lookups,
            # upload attachment, credit reservation, queue publication or
            # provider dispatch.
            from app.services.production.quote_gate import require_approved_production_quote

            require_approved_production_quote()

        if not settings.generations_enabled:
            raise GenerationsDisabledError("Generation is temporarily disabled")

        if idempotency_key is not None and (not idempotency_key or len(idempotency_key) > 128):
            raise InvalidGenerationParamsError(
                "Idempotency-Key must contain between 1 and 128 characters",
                details={"reason": "invalid_idempotency_key"},
            )

        request_identity = {
            "operation": "generation.create",
            "user_id": user_id,
            "generation_type": generation_type,
            "model_id": model_id,
            "quality_mode": quality_mode,
            "prompt": prompt,
            "input_s3_key": input_s3_key,
            "secondary_input_s3_key": secondary_input_s3_key,
            "duration_seconds": duration_seconds,
            "resolution": resolution,
            "aspect_ratio": aspect_ratio,
            "num_images": num_images,
            "target_language": target_language,
            "project_id": project_id,
            "shot_id": shot_id,
            "production_id": production_id,
            "character_id": character_id,
            "reservation_safety_margin": reservation_safety_margin,
        }
        request_fingerprint = _settings_fingerprint(request_identity)

        def existing_response(existing: Generation) -> GenerationResponse:
            stored = (existing.metadata_json or {}).get("idempotency")
            stored_fingerprint = (
                stored.get("request_fingerprint") if isinstance(stored, dict) else None
            )
            if stored_fingerprint is not None:
                matches = stored_fingerprint == request_fingerprint
            else:
                # Compatibility for rows created before request fingerprints
                # were recorded. Accept only a provable match against stored
                # fields; otherwise fail closed instead of guessing.
                metadata = existing.metadata_json or {}
                pricing_snapshot = metadata.get("pricing_snapshot") or {}
                matches = (
                    model_id is not None
                    and existing.type == generation_type
                    and existing.model_id == model_id
                    and existing.prompt == prompt
                    and existing.input_s3_key == input_s3_key
                    and existing.secondary_input_s3_key == secondary_input_s3_key
                    and existing.duration_seconds == duration_seconds
                    and existing.resolution == resolution
                    and existing.aspect_ratio == aspect_ratio
                    and int(metadata.get("num_images", 1)) == num_images
                    and metadata.get("target_language") == target_language
                    and metadata.get("quality_mode", "medium") == quality_mode
                    and existing.project_id == project_id
                    and existing.shot_id == shot_id
                    and existing.production_id == production_id
                    and existing.character_id == character_id
                    and float(pricing_snapshot.get("reservation_safety_margin", 1.0))
                    == float(reservation_safety_margin)
                )
            if not matches:
                raise IdempotencyConflictError(
                    "This Idempotency-Key was already used for a different generation request",
                    details={"generation_id": existing.id, "reason": "request_mismatch"},
                )
            return to_response(existing)

        if idempotency_key:
            existing = await self.generations.get_by_idempotency_key(user_id, idempotency_key)
            if existing:
                return existing_response(existing)

        from app.services.storage.upload_records import require_validated_direct_uploads

        await require_validated_direct_uploads(
            self.session,
            user_id=user_id,
            keys=[input_s3_key, secondary_input_s3_key],
            attach=True,
            project_id=project_id,
        )

        moderation = moderation_service.check_prompt(prompt)
        if moderation.verdict == ModerationVerdict.BLOCK:
            raise ContentModerationError(
                "This request was rejected by content moderation",
                details={"reasons": moderation.reasons},
            )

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
            effective_provider = (
                "fake"
                if settings.generation_provider == "fake"
                else model.get("provider", settings.generation_provider)
            )
            if not provider_is_configured(effective_provider):
                raise InvalidGenerationParamsError(
                    f"Provider '{effective_provider}' is not configured",
                    details={
                        "model_id": model_id,
                        "provider": effective_provider,
                        "reason": "provider_not_configured",
                    },
                )
        else:
            model = await select_with_fallback(
                self.session,
                RoutingRequest(
                    capability=generation_type,
                    quality_mode=quality_mode,
                    duration_seconds=duration_seconds,
                ),
                max_attempts=1,
            )
            if not model:
                raise InvalidGenerationParamsError(
                    f"No configured model is available for {generation_type} at quality '{quality_mode}'",
                    details={"generation_type": generation_type, "quality_mode": quality_mode},
                )
            model = model[0]
            model_id = model["id"]
        # T05: the provider actually used for this generation. It is recorded
        # in the approval snapshot, because an approval is only meaningful for
        # the provider that will bill it — fake mode is a testing override and
        # must be visible as such rather than looking like a production provider.
        effective_provider = (
            "fake"
            if settings.generation_provider == "fake"
            else (model.get("provider") or settings.generation_provider)
        )
        if (
            generation_type in (GenerationType.TEXT_TO_VIDEO, GenerationType.IMAGE_TO_VIDEO)
            and resolution is None
        ):
            from app.services.generation.capabilities import get_capabilities

            supported = get_capabilities(model).get("resolutions", [])
            resolution = "720p" if "720p" in supported else (supported[0] if supported else None)
        _model_specific_validation(
            model_id,
            generation_type,
            duration_seconds,
            resolution,
            aspect_ratio,
            has_image_input=bool(input_s3_key)
            and generation_type
            in (
                GenerationType.IMAGE_TO_IMAGE,
                GenerationType.IMAGE_TO_VIDEO,
                GenerationType.AVATAR,
            ),
            has_audio_input=bool(secondary_input_s3_key)
            and generation_type in (GenerationType.AVATAR, GenerationType.AUDIO_REPLACE),
        )

        # Browser media metadata is useful for the pre-generation quote, but it
        # is user-controlled and cannot be trusted for credit reservations.
        # Verify duration from the private S3 object before reserving credits.
        if generation_type in (
            GenerationType.AVATAR,
            GenerationType.VIDEO_TRANSLATION,
            GenerationType.AUDIO_REPLACE,
        ):
            duration_key = (
                secondary_input_s3_key if generation_type == GenerationType.AVATAR else input_s3_key
            )
            if not duration_key:
                raise InvalidGenerationParamsError(
                    "A source audio/video asset is required to estimate duration safely",
                    details={
                        "generation_type": generation_type,
                        "reason": "duration_source_missing",
                    },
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
                    details={
                        "verified_duration_seconds": verified_duration,
                        "max_duration_seconds": 900,
                    },
                )
            if duration_seconds is not None and abs(int(duration_seconds) - verified_duration) > 2:
                raise InvalidGenerationParamsError(
                    "The source duration changed since the estimate. Refresh the estimate and try again.",
                    details={
                        "estimated_duration_seconds": int(duration_seconds),
                        "verified_duration_seconds": verified_duration,
                    },
                )
            duration_seconds = verified_duration

        if generation_type in (
            GenerationType.TEXT_TO_VIDEO,
            GenerationType.IMAGE_TO_VIDEO,
            GenerationType.VIDEO_TRANSLATION,
            GenerationType.AUDIO_REPLACE,
        ):
            from app.services.entitlements import enforce_generation_entitlement

            await enforce_generation_entitlement(self.session, user_id, duration_seconds)

        # Serialize admission against the same per-user row lock used by the
        # credit ledger. Recheck the action identity after waiting: another
        # identical request may have committed while this request was blocked.
        await self.credits.lock_balance(user_id)
        if idempotency_key:
            existing = await self.generations.get_by_idempotency_key(user_id, idempotency_key)
            if existing:
                return existing_response(existing)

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
        elif pricing_duration_seconds is None and generation_type in (
            GenerationType.VIDEO_TRANSLATION,
            GenerationType.AUDIO_REPLACE,
        ):
            pricing_duration_seconds = settings.unknown_media_reservation_seconds
        reservation_cost_usd, credits = pricing.estimate_reservation(
            model,
            duration_seconds=pricing_duration_seconds,
            num_images=num_images,
            safety_margin=reservation_safety_margin,
        )
        provider_cost_estimate_usd = pricing.provider_cost_usd(
            model,
            duration_seconds=pricing_duration_seconds,
            num_images=num_images,
        )

        generation_id = generation_id or ("gen_" + uuid4().hex)
        # T05: immutable quote/approval record. It is written in the same
        # transaction as the reservation, so the credits that were approved and
        # the credits actually taken can never disagree — and a missing or
        # stale approval is refused at submission instead of guessed at.
        quoted_at = datetime.now(UTC).isoformat()
        settings_snapshot = {
            "generation_type": generation_type,
            "num_images": num_images,
            "duration_seconds": duration_seconds,
            "resolution": resolution,
            "aspect_ratio": aspect_ratio,
            "target_language": target_language,
            "quality_mode": quality_mode,
        }
        settings_hash = _settings_fingerprint(settings_snapshot)
        row = Generation(
            id=generation_id,
            user_id=user_id,
            type=generation_type,
            status=GenerationStatus.QUEUED,
            model_id=model_id,
            prompt=prompt,
            input_s3_key=input_s3_key,
            secondary_input_s3_key=secondary_input_s3_key,
            resolution=resolution,
            aspect_ratio=aspect_ratio,
            duration_seconds=duration_seconds,
            estimated_provider_cost_usd=Decimal(str(provider_cost_estimate_usd)),
            credits_reserved=credits,
            idempotency_key=idempotency_key,
            project_id=project_id,
            shot_id=shot_id,
            production_id=production_id,
            character_id=character_id,
            moderation_verdict=moderation.verdict,
            metadata_json={
                "idempotency": {
                    "version": 1,
                    "request_fingerprint": request_fingerprint,
                },
                "num_images": num_images,
                "target_language": target_language,
                "quality_mode": quality_mode,
                "capabilities_snapshot": model.get("capabilities"),
                "model_snapshot": {
                    "model_id": model["id"],
                    "provider": effective_provider,
                    "provider_model_id": model.get("provider_model_id"),
                    "capabilities": model.get("capabilities"),
                },
                "settings_snapshot": {**settings_snapshot, "settings_hash": settings_hash},
                "quote_snapshot": {
                    "version": CREDIT_APPROVAL_VERSION,
                    "credits": credits,
                    "estimated_reservation_cost_usd": float(reservation_cost_usd),
                    "estimated_provider_cost_usd": float(provider_cost_estimate_usd),
                    "reservation_safety_margin": reservation_safety_margin,
                    "quoted_at": quoted_at,
                },
                "pricing_snapshot": {
                    "provider": model.get("provider"),
                    "provider_model_id": model.get("provider_model_id"),
                    "estimated_provider_cost_usd": float(provider_cost_estimate_usd),
                    "estimated_reservation_cost_usd": float(reservation_cost_usd),
                    "reservation_safety_margin": reservation_safety_margin,
                    "cost_strategy": model.get("cost_strategy", "catalog_unit_price"),
                    "cost_estimate_basis": model.get(
                        "cost_estimate_basis", "catalog price snapshot"
                    ),
                    "modal_cost_rate_version": settings.modal_cost_rate_version
                    if model.get("provider") == "modal"
                    else None,
                    "reservation_duration_seconds": pricing_duration_seconds,
                },
                "approval_snapshot": {
                    "version": CREDIT_APPROVAL_VERSION,
                    "approved_credits": credits,
                    "approved_provider": effective_provider,
                    "approved_model_id": model["id"],
                    "approved_provider_model_id": model.get("provider_model_id"),
                    "approved_settings_hash": settings_hash,
                    "approved_reservation_cost_usd": float(reservation_cost_usd),
                    "approved_at": quoted_at,
                },
            },
        )
        self.generations.add(row)
        try:
            # The generation row must exist before the reservation ledger row
            # that references it: the two inserts have no ORM relationship to
            # order them, and a duplicate idempotency key must raise here (or
            # at commit) inside this recovery block, not as a raw 500.
            await self.session.flush()
            if after_create_flush is not None:
                after_create_flush(generation_id)
            await self.credits.reserve(
                user_id, generation_id, credits, f"Reserved for {model['name']} ({generation_type})"
            )
            await (
                self.session.commit()
            )  # transaction A ends here — no open transaction during the provider call below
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
                    return existing_response(existing)
            raise

        # Reservation and a recoverable queue intent are committed together.
        # Redis publication is a separate hand-off and may have an ambiguous
        # acknowledgement; the scheduler can re-publish the stable job ID.
        try:
            from app.jobs.queue import enqueue_generation_submission

            await enqueue_generation_submission(generation_id)
        except Exception as exc:  # noqa: BLE001
            await self.session.rollback()
            queued_row = await self.generations.get_for_update(generation_id)
            if queued_row and not GenerationStatus(queued_row.status).is_terminal:
                queued_row.metadata_json = {
                    **(queued_row.metadata_json or {}),
                    "queue_handoff": {
                        "status": "uncertain",
                        "detected_at": datetime.now(UTC).isoformat(),
                        "reason": "enqueue_acknowledgement_unknown",
                    },
                }
                await self.session.commit()
            raise ProviderSubmissionError(
                "Generation queue is temporarily unavailable",
                details={"generation_id": generation_id},
            ) from exc
        logger.info(
            "generation_queued",
            generation_id=generation_id,
            type=generation_type,
            model=model_id,
            credits=credits,
        )
        return to_response(row)

    async def submit_queued(self, generation_id: str) -> None:
        """Submit a reserved generation from the durable ARQ queue.

        The API transaction only reserves credits and creates the generation.
        Network/provider calls happen in a worker so slow Fal/Modal submissions
        cannot consume API event-loop capacity or hold database connections.
        """
        row = await self.generations.get_for_update(generation_id)
        if not row:
            return
        dispatch_intent = (row.metadata_json or {}).get("dispatch_intent")
        if (
            isinstance(dispatch_intent, dict)
            and dispatch_intent.get("status") == "outcome_unknown"
            and ((row.metadata_json or {}).get("reconciliation") or {}).get("status") == "required"
        ):
            return
        if (
            not row.provider_request_id
            and isinstance(dispatch_intent, dict)
            and dispatch_intent.get("status") in {"possibly_sent", "outcome_unknown", "admitted"}
        ):
            if claim_is_active(row.metadata_json):
                # The original worker may still be in the provider call. Its
                # committed dispatch marker protects crash recovery, while the
                # live lease protects normal concurrent execution.
                return
            # A previous worker crossed the durable pre-dispatch boundary. Its
            # process may have died after provider acceptance, so lease expiry
            # is not evidence that another paid submission is safe.
            model = _pinned_model(row)
            await self._mark_submission_outcome_unknown(
                row.id,
                row.user_id,
                error_message="A previous dispatch may have reached the provider; automatic resubmission is blocked.",
                production_id=row.production_id,
                production_task_id=None,
                provider=model.get("provider"),
                model_id=row.model_id,
                estimated_cost_usd=float(
                    (row.metadata_json or {})
                    .get("pricing_snapshot", {})
                    .get("estimated_provider_cost_usd")
                    or 0
                ),
                attempts_made=int(dispatch_intent.get("attempt_number") or 1),
                attempted_model_ids=[row.model_id],
                provider_request_id=dispatch_intent.get("provider_request_id"),
            )
            return
        # T06: a user cancellation request is not a provider cancellation. A job
        # the provider was never told about can be settled safely, but the
        # request itself never refunds — see `_settle_unsubmitted_cancellation`.
        if GenerationStatus(row.status) == GenerationStatus.CANCELLATION_REQUESTED:
            if row.provider_request_id:
                await self.session.commit()
                await self._enqueue_provider_cancel_request(row)
                return
            await self._settle_unsubmitted_cancellation(row)
            return
        if row.status != GenerationStatus.QUEUED or row.provider_request_id:
            return
        # T05: no submission without a valid, bound credit approval. A row that
        # cannot prove its approved spend stays queued for reconciliation
        # instead of being sent to a provider at an unknown price.
        GenerationService.assert_credit_approval(
            row,
            int(row.credits_reserved),
            approval_version=CREDIT_APPROVAL_VERSION,
        )
        # The row lock is released below before the provider call. Persist a
        # short-lived claim in the same transaction that reads `queued`, so a
        # second worker waiting on this lock sees the committed claim and
        # returns instead of submitting the same generation again.
        claimed_metadata = acquire_submission_claim(row.metadata_json)
        if claimed_metadata is None:
            logger.info("generation_submission_already_claimed", generation_id=generation_id)
            return
        row.metadata_json = claimed_metadata
        # T05: the approved endpoint, not whatever the catalog says today.
        model = _pinned_model(row)
        generation_type = row.type
        duration_seconds = int(row.duration_seconds) if row.duration_seconds is not None else None
        resolution = row.resolution
        aspect_ratio = row.aspect_ratio
        num_images = int((row.metadata_json or {}).get("num_images", 1))
        target_language = (row.metadata_json or {}).get("target_language")
        pricing_duration_seconds = duration_seconds
        if pricing_duration_seconds is None:
            pricing_duration_seconds = (
                (row.metadata_json or {}).get("pricing_snapshot") or {}
            ).get("reservation_duration_seconds")

        prompt = row.prompt
        input_s3_key = row.input_s3_key
        secondary_input_s3_key = row.secondary_input_s3_key
        credits = int(row.credits_reserved)
        user_id = row.user_id
        await self.session.commit()

        # T05/T06: retries are pinned to the approved provider, model and
        # endpoint. A transient failure may be retried a bounded number of
        # times, but it can never switch to a different model — that would be an
        # unapproved purchase at a different price. A replacement requires an
        # explicit customer approval and a fresh quote, which this path cannot
        # grant itself.
        attempted_model_ids = [row.model_id]
        submission: ProviderSubmission | None = None
        last_error_message = ""
        attempts_made = 0

        production_task_id = None
        if row.shot_id:
            from app.orchestration import dag

            task = await dag.get_task_for_shot(self.session, row.shot_id)
            production_task_id = task.id if task else None

        for attempt in range(settings.max_generation_retry_attempts):
            attempts_made = attempt + 1
            attempt_cost_usd, _attempt_credits = pricing.estimate_reservation(
                model,
                duration_seconds=pricing_duration_seconds,
                num_images=num_images,
            )
            dispatch_id = "dispatch_" + uuid4().hex
            row.metadata_json = {
                **(row.metadata_json or {}),
                "dispatch_intent": {
                    "dispatch_id": dispatch_id,
                    "attempt_number": attempts_made,
                    "status": "possibly_sent",
                    "provider": model.get("provider"),
                    "model_id": model["id"],
                    "created_at": datetime.now(UTC).isoformat(),
                },
            }
            await self.session.commit()
            try:
                submission = await self._submit_to_provider(
                    model=model,
                    generation_type=generation_type,
                    prompt=prompt,
                    input_s3_key=input_s3_key,
                    secondary_input_s3_key=secondary_input_s3_key,
                    duration_seconds=duration_seconds,
                    resolution=resolution,
                    aspect_ratio=aspect_ratio,
                    num_images=num_images,
                    target_language=target_language,
                )
                await self._record_attempt(
                    generation_id=generation_id,
                    production_id=row.production_id,
                    production_task_id=production_task_id,
                    user_id=user_id,
                    provider=model.get("provider"),
                    model_id=model["id"],
                    status=GenerationAttemptStatus.SUCCEEDED,
                    estimated_cost_usd=float(attempt_cost_usd),
                    response_metadata={"provider_request_id": submission.provider_request_id},
                )
                break
            except Exception as exc:  # noqa: BLE001 - classified below, not blindly swallowed
                last_error_message = str(exc)
                error_class = classify_exception(exc)
                is_last_attempt = attempt == settings.max_generation_retry_attempts - 1
                if _submission_outcome_is_unknown(exc):
                    # The request may or may not have reached the provider, so
                    # retrying could pay for and run the job twice. Hold the
                    # reservation and hand the generation to reconciliation.
                    await self._mark_submission_outcome_unknown(
                        generation_id,
                        user_id,
                        error_message=last_error_message,
                        production_id=row.production_id,
                        production_task_id=production_task_id,
                        provider=model.get("provider"),
                        model_id=model["id"],
                        estimated_cost_usd=float(attempt_cost_usd),
                        attempts_made=attempts_made,
                        attempted_model_ids=attempted_model_ids,
                        provider_request_id=getattr(exc, "request_id", None),
                    )
                    exc.generation_id = generation_id
                    raise
                await self._record_attempt(
                    generation_id=generation_id,
                    production_id=row.production_id,
                    production_task_id=production_task_id,
                    user_id=user_id,
                    provider=model.get("provider"),
                    model_id=model["id"],
                    status=GenerationAttemptStatus.FAILED,
                    failure_type=error_class,
                    error=last_error_message,
                    estimated_cost_usd=float(attempt_cost_usd),
                )
                current = await self.generations.get_for_update(generation_id)
                if current:
                    metadata = dict(current.metadata_json or {})
                    intent = dict(metadata.get("dispatch_intent") or {})
                    if intent.get("dispatch_id") == dispatch_id:
                        intent.update({"status": "not_sent", "failure_class": error_class})
                        metadata["dispatch_intent"] = intent
                        current.metadata_json = metadata
                        await self.session.commit()
                logger.warning(
                    "generation_submission_attempt_failed",
                    generation_id=generation_id,
                    model_id=model["id"],
                    attempt=attempts_made,
                    error_class=error_class,
                    error=last_error_message,
                )
                if error_class != ProviderErrorClass.TRANSIENT or is_last_attempt:
                    await self._fail_and_refund(
                        generation_id,
                        user_id,
                        credits,
                        "PROVIDER_SUBMIT_FAILED",
                        last_error_message,
                        retry_count=attempts_made,
                        attempted_model_ids=attempted_model_ids,
                    )
                    # gap-closure (0006): attach the generation_id to the
                    # exception itself so a caller like
                    # MovieService._submit_generation_for can still link
                    # the Shot to the (refunded) Generation for
                    # traceability, even though the call failed.
                    exc.generation_id = generation_id
                    raise
                logger.info(
                    "generation_submission_retrying_pinned_model",
                    generation_id=generation_id,
                    model_id=model["id"],
                    attempt=attempts_made,
                )

        assert (
            submission is not None
        )  # loop only exits via `break` (success) or `raise` (exhausted)

        row = await self.generations.get_for_update(generation_id)
        if not row:
            return
        if GenerationStatus(row.status) == GenerationStatus.CANCELLATION_REQUESTED:
            # T06 race: the user cancelled while this worker's provider call was
            # in flight, and the provider accepted it. Discarding the submission
            # here would leave `provider_request_id` NULL, so the eventual
            # completion webhook could not be correlated and a later settlement
            # could refund a job that is still running (and billable). Record the
            # authoritative submission evidence instead; the provider callback
            # remains the only thing that may settle this row.
            row.model_id = model["id"]
            row.provider_request_id = submission.provider_request_id
            row.started_at = datetime.now(timezone.utc)
            row.retry_count = attempts_made - 1
            row.attempted_model_ids = attempted_model_ids
            metadata = release_submission_claim(row.metadata_json)
            metadata["dispatch_intent"] = {
                **(metadata.get("dispatch_intent") or {}),
                "status": "admitted",
                "provider_request_id": submission.provider_request_id,
            }
            cancellation = dict((metadata or {}).get("cancellation") or {})
            cancellation["provider_contacted"] = True
            cancellation["provider_request_id"] = submission.provider_request_id
            metadata["cancellation"] = cancellation
            row.metadata_json = metadata
            await self.session.commit()
            await self._replay_pending_provider_callback(submission.provider_request_id)
            await self._enqueue_provider_cancel_request(row)
            logger.info(
                "generation_submitted_after_cancellation_requested",
                generation_id=generation_id,
                model=model["id"],
                provider_request_id=submission.provider_request_id,
                credits=credits,
            )
            return
        if GenerationStatus(row.status) != GenerationStatus.QUEUED:
            return
        row.model_id = model["id"]
        row.provider_request_id = submission.provider_request_id
        row.status = GenerationStatus.PROCESSING
        row.started_at = datetime.now(timezone.utc)
        row.retry_count = attempts_made - 1
        row.attempted_model_ids = attempted_model_ids
        row.metadata_json = release_submission_claim(row.metadata_json)
        row.metadata_json["dispatch_intent"] = {
            **(row.metadata_json.get("dispatch_intent") or {}),
            "status": "admitted",
            "provider_request_id": submission.provider_request_id,
        }
        await self.session.commit()
        await self._replay_pending_provider_callback(submission.provider_request_id)
        dispatch(
            GenerationSubmitted.now(
                generation_id=generation_id,
                user_id=user_id,
                generation_type=generation_type,
                model_id=model["id"],
                credits_reserved=credits,
            )
        )
        logger.info(
            "generation_submitted",
            generation_id=generation_id,
            type=generation_type,
            model=model["id"],
            credits=credits,
            retry_count=row.retry_count,
        )

    async def _replay_pending_provider_callback(self, provider_request_id: str) -> None:
        """Replay a callback durably received before its provider ID was bound."""
        from app.models.webhook_event import WebhookEvent

        pending = (
            await self.session.execute(
                select(WebhookEvent).where(
                    WebhookEvent.provider == "fal",
                    WebhookEvent.provider_event_id == provider_request_id,
                    WebhookEvent.processed.is_(False),
                )
            )
        ).scalar_one_or_none()
        if pending is None:
            return
        from app.webhooks.fal import handle_fal_webhook

        await handle_fal_webhook(self.session, pending.payload)

    async def _mark_submission_outcome_unknown(
        self,
        generation_id: str,
        user_id: str,
        *,
        error_message: str,
        production_id: str | None,
        production_task_id: str | None,
        provider: str | None,
        model_id: str,
        estimated_cost_usd: float,
        attempts_made: int,
        attempted_model_ids: list[str],
        provider_request_id: str | None = None,
    ) -> None:
        """Hold a generation whose provider submission may have been accepted.

        T05/T06 acceptance: an unknown outcome holds the reservation instead of
        refunding or retrying. The generation is left in `processing` with
        `PROVIDER_OUTCOME_UNKNOWN` and an explicit `reconciliation.required`
        marker, so the ledger still accounts for credits that may have bought a
        running job. Only a confirmed outcome (provider callback or an operator/
        reconciliation job) may settle it.
        """
        await self.session.rollback()
        row = await self.generations.get_for_update(generation_id)
        if not row or GenerationStatus(row.status).is_terminal:
            return
        row.status = GenerationStatus.PROCESSING
        row.provider_request_id = provider_request_id
        row.error_code = "PROVIDER_OUTCOME_UNKNOWN"
        row.error_message = error_message[:2000]
        row.retry_count = max(int(row.retry_count or 0), attempts_made - 1)
        row.attempted_model_ids = attempted_model_ids
        row.metadata_json = {
            **release_submission_claim(row.metadata_json),
            "dispatch_intent": {
                **((row.metadata_json or {}).get("dispatch_intent") or {}),
                "status": "outcome_unknown",
                "provider_request_id": provider_request_id,
            },
            "reconciliation": {
                **((row.metadata_json or {}).get("reconciliation") or {}),
                "status": "required",
                "reason": "provider_submission_outcome_unknown",
                "detected_at": datetime.now(UTC).isoformat(),
                "attempted_model_id": model_id,
                "provider_request_id": provider_request_id,
                "credits_held": int(row.credits_reserved),
            },
        }
        # The attempt row is written after the rollback above so it survives as
        # the audit record of the ambiguous call instead of being discarded.
        await self._record_attempt(
            generation_id=generation_id,
            production_id=production_id,
            production_task_id=production_task_id,
            user_id=user_id,
            provider=provider,
            model_id=model_id,
            status=GenerationAttemptStatus.FAILED,
            failure_type="unknown",
            error=error_message,
            estimated_cost_usd=estimated_cost_usd,
            response_metadata={"provider_request_id": provider_request_id},
        )
        from app.models.admin_review import AdminReviewCase, AdminReviewEvent

        review_case = await self.session.execute(
            select(AdminReviewCase).where(AdminReviewCase.generation_id == generation_id)
        )
        if review_case.scalar_one_or_none() is None:
            case_id = "review_" + uuid4().hex
            self.session.add(
                AdminReviewCase(
                    id=case_id,
                    generation_id=generation_id,
                    user_id=user_id,
                    provider=provider,
                    status="open",
                    reason="provider_submission_outcome_unknown",
                    evidence_json={
                        "attempted_model_id": model_id,
                        "attempts_made": attempts_made,
                        "provider_request_id": provider_request_id,
                        "credits_held": int(row.credits_reserved),
                    },
                )
            )
            self.session.add(
                AdminReviewEvent(
                    id="revent_" + uuid4().hex,
                    case_id=case_id,
                    actor_id="system:generation_submission",
                    actor_role="system",
                    action="case_opened",
                    details_json={
                        "generation_id": generation_id,
                        "reason": "provider_submission_outcome_unknown",
                    },
                )
            )
        await self.session.commit()
        logger.warning(
            "generation_submission_outcome_unknown",
            generation_id=generation_id,
            model_id=model_id,
            attempts=attempts_made,
        )

    async def handle_provider_error(
        self, row: Generation, *, error_message: str, status_code: int | None = None
    ) -> None:
        """Called from the fal webhook handler (webhooks/fal.py) when a
        provider reports ERROR for a generation that already has a
        provider_request_id — i.e. an async failure, as opposed to the
        synchronous submission-time failures `create()` handles itself
        above. Same transient/permanent decision, applied after the fact:
        resubmit against the next fallback model, or refund. Caller
        (webhook handler) owns the transaction and commits afterward —
        this method only mutates `row` and calls CreditService, matching
        every other method's caller-commits convention in this file."""
        # Duplicate-refund guard (T11B): an error callback can be delivered
        # more than once, or two handlers can process it concurrently. Take
        # the row lock every settlement path uses and stop on a terminal row:
        # the first handler commits `REFUNDED`, which is the only thing that
        # releases this lock, so a competing handler re-reads the settled row
        # instead of refunding the same reservation again.
        row = await self.generations.get_for_update(row.id)
        if not row or GenerationStatus(row.status).is_terminal:
            return
        error_class = classify_error(error_message, status_code=status_code)
        # Close the current attempt with whatever cost telemetry the provider
        # supplied before a fallback is queued or credits are refunded. This
        # keeps failed paid calls visible in the attempt audit trail.
        from sqlalchemy import select

        latest_attempt = (
            await self.session.execute(
                select(GenerationAttempt)
                .where(GenerationAttempt.generation_id == row.id)
                .order_by(GenerationAttempt.attempt_number.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if latest_attempt and latest_attempt.model_id == row.model_id:
            metadata = row.metadata_json or {}
            runtime_cost = metadata.get("provider_runtime_cost_estimate_usd")
            latest_attempt.status = GenerationAttemptStatus.FAILED
            latest_attempt.error = error_message[:2000]
            latest_attempt.completed_at = datetime.now(timezone.utc)
            attempt_cost = (
                runtime_cost if runtime_cost is not None else latest_attempt.estimated_cost_usd
            )
            attempt_cost_source = (
                metadata.get("provider_cost_source", "modal_runtime_estimate")
                if runtime_cost is not None
                else "catalog_estimate"
            )
            if attempt_cost is not None:
                row.metadata_json = dict(row.metadata_json or {})
                latest_attempt.actual_cost_usd = attempt_cost
                latest_attempt.actual_cost_source = attempt_cost_source
                prior_failed_cost = float(
                    metadata.get("failed_attempt_cost_estimate_usd_total", 0) or 0
                )
                failed_total = prior_failed_cost + float(attempt_cost)
                row.metadata_json["failed_attempt_cost_estimate_usd_total"] = round(failed_total, 8)
                row.metadata_json["failed_attempt_cost_sources"] = [
                    *(metadata.get("failed_attempt_cost_sources") or []),
                    {
                        "model_id": row.model_id,
                        "source": attempt_cost_source,
                        "estimated_cost_usd": round(float(attempt_cost), 8),
                    },
                ]
                row.actual_provider_cost_usd = round(failed_total, 8)
                row.actual_cost_source = (
                    attempt_cost_source if prior_failed_cost == 0 else "mixed_estimates"
                )
            latest_attempt.response_metadata = {
                **(latest_attempt.response_metadata or {}),
                **{
                    key: metadata[key]
                    for key in (
                        "runtime_seconds",
                        "gpu_seconds",
                        "model_load_seconds",
                        "inference_seconds",
                        "provider_runtime_cost_estimate_usd",
                        "provider_cost_source",
                        "modal_cost_rate_version",
                    )
                    if key in metadata
                },
            }
            # Do not let the failed provider's cost telemetry be attributed to
            # a later fallback provider's output. The failed attempt retains it.
            row.metadata_json = dict(row.metadata_json or {})
            for key in (
                "runtime_seconds",
                "gpu_seconds",
                "model_load_seconds",
                "inference_seconds",
                "provider_runtime_cost_estimate_usd",
                "provider_cost_source",
                "modal_cost_rate_version",
            ):
                row.metadata_json.pop(key, None)
        attempted = list(row.attempted_model_ids or [row.model_id])
        can_retry = (
            error_class == ProviderErrorClass.TRANSIENT
            and row.retry_count < settings.max_generation_retry_attempts - 1
        )

        # T06: a retry is pinned to the approved provider, model and endpoint.
        # Selecting a different model here would be an unapproved replacement at
        # an unapproved price, so this path retries the same pinned entry or
        # fails — it never substitutes.
        retry_model = None
        retry_cost = None
        if can_retry:
            candidate = _pinned_model(row)
            reservation_duration = row.duration_seconds
            if reservation_duration is None:
                reservation_duration = (
                    (row.metadata_json or {}).get("pricing_snapshot") or {}
                ).get("reservation_duration_seconds")
            potential_cost, potential_credits = pricing.estimate_reservation(
                candidate,
                duration_seconds=float(reservation_duration)
                if reservation_duration is not None
                else None,
                num_images=1,
            )
            if potential_credits <= int(row.credits_reserved):
                retry_model, retry_cost = candidate, potential_cost
            else:
                logger.warning(
                    "generation_retry_requires_fresh_approval",
                    generation_id=row.id,
                    model_id=candidate["id"],
                    required_credits=potential_credits,
                    approved_credits=int(row.credits_reserved),
                )

        production_task_id = None
        if row.shot_id:
            from app.orchestration import dag

            task = await dag.get_task_for_shot(self.session, row.shot_id)
            production_task_id = task.id if task else None

        if retry_model is not None:
            try:
                submission = await self._submit_to_provider(
                    model=retry_model,
                    generation_type=row.type,
                    prompt=row.prompt,
                    input_s3_key=row.input_s3_key,
                    secondary_input_s3_key=row.secondary_input_s3_key,
                    duration_seconds=float(row.duration_seconds)
                    if row.duration_seconds is not None
                    else None,
                    resolution=row.resolution,
                    aspect_ratio=row.aspect_ratio,
                    num_images=1,
                    target_language=None,
                )
            except Exception as exc:  # noqa: BLE001 - the retry itself failed; fall through to refund
                logger.warning(
                    "generation_retry_resubmit_failed",
                    generation_id=row.id,
                    model_id=retry_model["id"],
                    error=str(exc),
                )
                await self._record_attempt(
                    generation_id=row.id,
                    production_id=row.production_id,
                    production_task_id=production_task_id,
                    user_id=row.user_id,
                    provider=retry_model.get("provider"),
                    model_id=retry_model["id"],
                    status=GenerationAttemptStatus.FAILED,
                    failure_type=ProviderErrorClass.TRANSIENT,
                    error=str(exc),
                )
            else:
                # The model, endpoint and approved quote are unchanged by a
                # pinned retry, so the approval/model/pricing snapshots are left
                # exactly as they were approved.
                row.provider_request_id = submission.provider_request_id
                row.retry_count += 1
                row.attempted_model_ids = attempted
                row.status = GenerationStatus.PROCESSING
                row.error_code = None
                row.error_message = None
                await self._record_attempt(
                    generation_id=row.id,
                    production_id=row.production_id,
                    production_task_id=production_task_id,
                    user_id=row.user_id,
                    provider=retry_model.get("provider"),
                    model_id=retry_model["id"],
                    status=GenerationAttemptStatus.SUCCEEDED,
                    estimated_cost_usd=float(retry_cost or 0),
                    response_metadata={"provider_request_id": submission.provider_request_id},
                )
                logger.info(
                    "generation_retry_resubmitted_pinned_model",
                    generation_id=row.id,
                    model_id=retry_model["id"],
                    retry_count=row.retry_count,
                )
                return

        # No transient retry available (permanent error, retries exhausted,
        # or the fallback submission itself raised) — refund, same
        # end-state as the pre-audit code, but now the reason is recorded.
        await self.credits.refund(
            row.user_id, row.id, row.credits_reserved, f"Refund: provider error ({error_class})"
        )
        row.status = GenerationStatus.REFUNDED
        row.error_code = (
            "FAL_GENERATION_FAILED"
            if not can_retry and error_class == ProviderErrorClass.PERMANENT
            else "FAL_GENERATION_FAILED_RETRIES_EXHAUSTED"
        )
        row.error_message = error_message[:2000]
        row.failed_at = datetime.now(timezone.utc)
        if row.production_id:
            from app.services.production.budget_service import ProductionBudgetService

            await ProductionBudgetService(self.session).record_refund(
                row.production_id, generation_id=row.id, amount=row.credits_reserved
            )
        dispatch(
            GenerationSubmissionFailed.now(
                generation_id=row.id,
                user_id=row.user_id,
                error_code=row.error_code,
                credits_refunded=row.credits_reserved,
            )
        )
        logger.warning(
            "generation_failed_after_retries",
            generation_id=row.id,
            error_class=error_class,
            retry_count=row.retry_count,
        )

    async def cancel(self, generation_id: str, user_id: str) -> GenerationResponse:
        """Record a user's cancellation *request* (T06).

        A request is not proof the provider stopped. Nothing is refunded here:
        the reservation stays held until an authoritative outcome arrives — the
        provider confirms cancellation (`confirm_provider_cancellation`), the
        job completes anyway (a completion callback stays authoritative and is
        settled by the normal charge path), or a worker settles a generation
        the provider was never told about (`_settle_unsubmitted_cancellation`).
        Repeating the request is idempotent.
        """
        from app.core.exceptions import GenerationNotFoundError

        row = await self.generations.get_for_update(generation_id)
        if not row or row.user_id != user_id:
            raise GenerationNotFoundError(
                "Generation not found", details={"generation_id": generation_id}
            )
        if GenerationStatus(row.status).is_terminal:
            raise GenerationNotCancellableError(
                "This generation has already finished and can no longer be cancelled",
                details={"generation_id": generation_id, "status": row.status},
            )
        if GenerationStatus(row.status) == GenerationStatus.CANCELLATION_REQUESTED:
            await self.session.commit()
            await self._enqueue_provider_cancel_request(row)
            return to_response(row)
        requested_at = datetime.now(UTC)
        row.status = GenerationStatus.CANCELLATION_REQUESTED
        row.metadata_json = {
            **(row.metadata_json or {}),
            "cancellation": {
                "status": "requested",
                "source": "user",
                "requested_at": requested_at.isoformat(),
                "provider_contacted": bool(row.provider_request_id),
                "provider_request_id": row.provider_request_id,
                "credits_held": int(row.credits_reserved) - int(row.credits_charged),
            },
        }
        await self.session.commit()
        await self._enqueue_provider_cancel_request(row)
        logger.info(
            "generation_cancellation_requested",
            generation_id=generation_id,
            user_id=user_id,
            provider_contacted=bool(row.provider_request_id),
        )
        return to_response(row)

    async def _enqueue_provider_cancel_request(self, row: Generation) -> None:
        cancellation = (row.metadata_json or {}).get("cancellation") or {}
        if not row.provider_request_id or cancellation.get("provider_cancel_status") in {
            "accepted",
            "rejected",
            "unsupported",
        }:
            return
        from app.jobs.queue import enqueue_provider_cancellation

        await enqueue_provider_cancellation(row.id)

    async def _settle_unsubmitted_cancellation(
        self,
        row: Generation,
        *,
        settled_by: str = "submission_worker",
        requested_before: datetime | None = None,
    ) -> bool:
        """Settle a cancellation request for a job the provider never received.

        Only valid while the generation has no `provider_request_id`: with no
        submission there is no provider outcome to wait for, so releasing the
        reservation cannot pay for a job that is still running. Uses the
        established idempotent refund path, so a re-delivered settlement is a
        no-op rather than a second credit.

        `provider_request_id IS NULL` alone is not proof of no submission: a
        worker can crash after a successful provider call but before persisting
        the request id, and a `SUCCEEDED` attempt row plus a live submission
        claim are the surviving evidence of that. Every precondition is
        therefore re-checked under the row lock inside the transaction that
        performs the settlement, so a stale caller or a reconciliation sweep
        racing a worker cannot refund a job the provider may already run.
        """
        row = await self.generations.get_for_update(row.id)
        if not row:
            return False
        if GenerationStatus(row.status) != GenerationStatus.CANCELLATION_REQUESTED:
            return False
        cancellation = (row.metadata_json or {}).get("cancellation") or {}
        if requested_before is not None:
            raw_requested_at = cancellation.get("requested_at")
            try:
                requested_at = datetime.fromisoformat(raw_requested_at)
            except (TypeError, ValueError):
                return False
            if requested_at.tzinfo is None:
                requested_at = requested_at.replace(tzinfo=UTC)
            if requested_at > requested_before:
                return False
        if row.provider_request_id:
            return False
        if claim_is_active(row.metadata_json):
            logger.info(
                "generation_cancellation_settlement_deferred_submission_claim",
                generation_id=row.id,
            )
            return False
        if await self._has_succeeded_attempt(row.id):
            logger.warning(
                "generation_cancellation_settlement_blocked_by_succeeded_attempt",
                generation_id=row.id,
            )
            return False
        refundable = int(row.credits_reserved) - int(row.credits_charged)
        await self.credits.refund(
            row.user_id, row.id, refundable, "Cancelled by user before provider submission"
        )
        settled_at = datetime.now(UTC)
        row.status = GenerationStatus.CANCELLED
        row.error_code = "CANCELLED_BY_USER"
        row.failed_at = settled_at
        row.metadata_json = {
            **(row.metadata_json or {}),
            "cancellation": {
                **cancellation,
                "status": "settled",
                "settled_at": settled_at.isoformat(),
                "settled_by": settled_by,
                "refunded_credits": refundable,
            },
        }
        if row.production_id:
            from app.services.production.budget_service import ProductionBudgetService

            await ProductionBudgetService(self.session).record_refund(
                row.production_id,
                generation_id=row.id,
                amount=refundable,
            )
        from app.services.generation.review_cases import resolve_cancellation_review_case

        await resolve_cancellation_review_case(
            self.session,
            row.id,
            case_id=cancellation.get("admin_review_case_id"),
            decision="provider_not_submitted",
            evidence={"settled_by": settled_by, "provider_request_id_present": False},
        )
        await self.session.commit()
        await self._fail_production_task(row, "Generation cancelled by user")
        logger.info(
            "generation_cancellation_settled_unsubmitted",
            generation_id=row.id,
            user_id=row.user_id,
            credits_refunded=refundable,
            settled_by=settled_by,
        )
        return True

    async def _has_succeeded_attempt(self, generation_id: str) -> bool:
        """True when a provider submission was already accepted for this row.

        A crash between the accepted provider call and the `provider_request_id`
        write leaves this attempt row behind; it is the durable proof that
        `provider_request_id IS NULL` does not mean "never submitted".
        """
        from sqlalchemy import select

        result = await self.session.execute(
            select(GenerationAttempt.id)
            .where(
                GenerationAttempt.generation_id == generation_id,
                GenerationAttempt.status == GenerationAttemptStatus.SUCCEEDED,
            )
            .limit(1)
        )
        return result.scalar_one_or_none() is not None

    async def _fail_production_task(self, row: Generation, reason: str) -> None:
        """Stop the shot's DAG task once its generation will never run."""
        if not row.shot_id:
            return
        from app.core.constants import ProductionTaskStatus
        from app.orchestration import dag, scheduler

        task = await dag.get_task_for_shot(self.session, row.shot_id)
        if task and not ProductionTaskStatus(task.status).is_terminal:
            task.status = ProductionTaskStatus.FAILED
            task.error = reason
            task.completed_at = datetime.now(UTC)
            await self.session.commit()
            await scheduler.on_task_completed(
                self.session, task.id, success=False, error=task.error
            )

    async def confirm_provider_cancellation(self, generation_id: str, *, reason: str) -> bool:
        """Settle a cancellation the provider itself confirmed.

        Unlike `cancel()` above, this is not a user request — the provider has
        already stopped the job, so there is no reason to keep the reservation
        held. Same settlement shape as a user cancellation: refund whatever is
        still reserved and move the row to `CANCELLED` in one transaction.

        Caller (webhook handler) owns the transaction and commits afterward —
        this method only mutates `row` and calls CreditService, matching every
        other settlement method's caller-commits convention in this file. It
        returns True only when it performed the settlement, so a re-delivery
        or a row that finished before the callback arrived is a no-op."""
        row = await self.generations.get_for_update(generation_id)
        # Duplicate-refund guard (T11B): the row lock is held from this read
        # until the caller commits, so a competing handler blocks here and
        # then sees the settled status instead of refunding a second time.
        if not row or GenerationStatus(row.status).is_terminal:
            return False
        refundable = row.credits_reserved - row.credits_charged
        await self.credits.refund(
            row.user_id, row.id, refundable, "Refund: provider confirmed cancellation"
        )
        row.status = GenerationStatus.CANCELLED
        row.error_code = "CANCELLED_BY_PROVIDER"
        row.failed_at = datetime.now(UTC)
        prior_cancellation = dict((row.metadata_json or {}).get("cancellation") or {})
        row.metadata_json = {
            **(row.metadata_json or {}),
            "cancellation": {"source": "provider", "reason": reason[:500]},
        }
        from app.services.generation.review_cases import resolve_cancellation_review_case

        await resolve_cancellation_review_case(
            self.session,
            row.id,
            case_id=prior_cancellation.get("admin_review_case_id"),
            decision="provider_confirmed_cancelled",
            evidence={"provider_reason": reason[:500]},
        )
        logger.info(
            "generation_cancelled_by_provider",
            generation_id=generation_id,
            user_id=row.user_id,
            credits_refunded=refundable,
            reason=reason,
        )
        return True

    async def _submit_to_provider(
        self,
        *,
        model: dict,
        generation_type: str,
        prompt: str | None,
        input_s3_key: str | None,
        secondary_input_s3_key: str | None,
        duration_seconds: int | None,
        resolution: str | None,
        aspect_ratio: str | None,
        num_images: int,
        target_language: str | None,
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
        provider_name = (
            "fake"
            if settings.generation_provider == "fake"
            else (model.get("provider") or settings.generation_provider)
        )
        provider = get_provider(provider_name)
        # `model` may carry the pinned endpoint/provider from the approval
        # snapshot; pass it through so the mapped endpoint is the approved one
        # rather than whatever the catalog says today (T05).
        provider_model_id, _args = build_arguments(
            model["id"],
            generation_type,
            prompt=prompt,
            input_url=presign_download(input_s3_key) if input_s3_key else None,
            secondary_input_url=presign_download(secondary_input_s3_key)
            if secondary_input_s3_key
            else None,
            duration_seconds=duration_seconds,
            resolution=resolution,
            aspect_ratio=aspect_ratio,
            num_images=num_images,
            target_language=target_language,
            model_override=model,
        )
        provider_model_id = model.get("provider_model_id") or provider_model_id
        image_url = presign_download(input_s3_key) if input_s3_key else None
        audio_url = presign_download(secondary_input_s3_key) if secondary_input_s3_key else None

        if generation_type == GenerationType.TEXT_TO_IMAGE:
            return await provider.submit_text_to_image(provider_model_id, prompt, **_args)
        if generation_type == GenerationType.IMAGE_TO_IMAGE:
            return await provider.submit_image_to_image(
                provider_model_id, prompt, image_url, **_args
            )
        if generation_type == GenerationType.TEXT_TO_VIDEO:
            return await provider.submit_text_to_video(provider_model_id, prompt, **_args)
        if generation_type == GenerationType.IMAGE_TO_VIDEO:
            return await provider.submit_image_to_video(
                provider_model_id, prompt, image_url, **_args
            )
        if generation_type == GenerationType.AVATAR:
            return await provider.submit_avatar(provider_model_id, image_url, audio_url)
        if generation_type == GenerationType.VIDEO_TRANSLATION:
            return await provider.submit_video_translation(
                provider_model_id, image_url, target_language or "en"
            )
        if generation_type == GenerationType.AUDIO_REPLACE:
            return await provider.submit_audio_replace(provider_model_id, image_url, audio_url)
        raise InvalidGenerationParamsError(f"Unsupported generation type: {generation_type}")

    async def _fail_and_refund(
        self,
        generation_id: str,
        user_id: str,
        credits: int,
        error_code: str,
        error_message: str,
        *,
        retry_count: int | None = None,
        attempted_model_ids: list[str] | None = None,
    ) -> None:
        await self.session.rollback()
        row = await self.generations.get_for_update(generation_id)
        # Duplicate-refund guard (T11B): the refund below is only ever
        # legitimate for a row that has not already been settled. The row
        # lock is held from this read until `commit()` releases it, so a
        # concurrent duplicate blocks here and then sees `REFUNDED` (or the
        # COMPLETED/CANCELLED/FAILED end state) instead of refunding twice.
        if not row or GenerationStatus(row.status).is_terminal:
            return
        await self.credits.refund(user_id, generation_id, credits, f"Refund: {error_code}")
        row.status = GenerationStatus.REFUNDED
        row.error_code = error_code
        row.error_message = error_message[:2000]
        row.failed_at = datetime.now(timezone.utc)
        row.metadata_json = release_submission_claim(row.metadata_json)
        # retry bookkeeping must be set here, after the rollback above,
        # not by the caller beforehand — an uncommitted assignment made
        # before this method's own rollback() would otherwise be lost.
        if retry_count is not None:
            row.retry_count = retry_count
        if attempted_model_ids is not None:
            row.attempted_model_ids = attempted_model_ids
        if row.production_id:
            from app.services.production.budget_service import ProductionBudgetService

            await ProductionBudgetService(self.session).record_refund(
                row.production_id,
                generation_id=row.id,
                amount=credits,
            )
        await self.session.commit()
        dispatch(
            GenerationSubmissionFailed.now(
                generation_id=generation_id,
                user_id=user_id,
                error_code=error_code,
                credits_refunded=credits,
            )
        )
        logger.warning(
            "generation_submission_failed", generation_id=generation_id, error_code=error_code
        )
