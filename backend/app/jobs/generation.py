"""FinalizeGenerationJob — what happens after the provider webhook confirms
a generation succeeded: download the output, move it into our own S3
bucket (never serve directly from the provider's temporary URL — those
expire and we lose the asset), generate a thumbnail for video, mark the
generation completed, and charge the reserved credits. On any failure here,
refund and mark failed — this is the second half of the reserve/charge
pattern that GenerationService starts.

This module defines *what* runs; workers/worker.py defines *how* (ARQ
config, concurrency, retries) — see the architecture plan's jobs vs.
workers split.

gap-closure (0007): a shot's Generation completing/failing now notifies
orchestration/scheduler.py's on_task_completed for that shot's SCENE task
— the real DAG's execution authority — instead of round 2's flat
`production_task.mark_scene_task_for_shot` + `MovieService.maybe_assemble`
(both deleted this round). Also records ProductionBudgetService charges/
refunds and updates the latest GenerationAttempt row (additive audit
history — see models/generation_attempt.py)."""
import asyncio
import hashlib
import tempfile
from datetime import datetime, timezone
from math import isfinite
from pathlib import Path

import httpx
from sqlalchemy import select, text

from app.core.config import settings
from app.core.constants import GenerationAttemptStatus, GenerationStatus
from app.core.database import system_session
from app.core.logging import get_logger
from app.events.bus import dispatch
from app.events.generation import GenerationCompleted, GenerationFailed
from app.models.generation import Generation
from app.repository.generations import GenerationRepository
from app.services.credits.service import CreditService
from app.services.generation.pricing import calculate_credits, estimate_reservation
from app.services.storage.inventory import register_stored_file
from app.services.media.ffmpeg import (
    generate_thumbnail,
    probe_duration_seconds,
    resize_video_to_output_resolution,
)
from app.services.providers.fal.catalog import get_model
from app.services.storage.s3 import download_to_path, object_exists, object_size, upload_from_path
from app.services.storage.upload_validation import validate_uploaded_file

logger = get_logger(__name__)


async def _ensure_system_context(session) -> None:
    """Re-establish transaction-local RLS system context after commit/rollback."""
    await session.execute(text("SELECT set_config('app.is_system_context', 'true', true)"))


async def _validate_provider_output(local_path: str, content_type: str, *, is_video: bool) -> float | None:
    """Validate provider media before it is made available or financially settled."""
    if not await asyncio.to_thread(validate_uploaded_file, local_path, content_type):
        raise ValueError("The provider output could not be validated as usable media.")
    if not is_video:
        return None

    duration = await probe_duration_seconds(local_path)
    if not isfinite(float(duration)) or float(duration) <= 0:
        raise ValueError("The provider output duration could not be verified.")
    return float(duration)


def _file_digest(local_path: str) -> tuple[str, int]:
    """Bind a validated local media file to its exact bytes and size."""
    digest = hashlib.sha256()
    size_bytes = 0
    with open(local_path, "rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
            size_bytes += len(chunk)
    return digest.hexdigest(), size_bytes


def _validated_output_key(row: Generation, digest: str, *, is_video: bool) -> str:
    """Content-addressed key: a later publish can never swap validated bytes."""
    extension = "mp4" if is_video else "png"
    return f"{settings.s3_output_prefix}/{row.user_id}/{row.id}-{digest}.{extension}"


def _publication_from_metadata(metadata: dict | None) -> dict:
    publication = dict((metadata or {}).get("result_publication") or {})
    if publication.get("status") not in {"validated", "published"}:
        return {}
    if not (
        isinstance(publication.get("object_key"), str)
        and isinstance(publication.get("sha256"), str)
        and isinstance(publication.get("size_bytes"), int)
    ):
        return {}
    return publication


def _stored_output_matches(publication: dict) -> bool:
    stored_size = object_size(publication["object_key"])
    if stored_size is None:
        return False
    if stored_size != publication["size_bytes"]:
        raise ValueError("Stored provider output does not match the validated result identity.")
    return True


def _publish_validated_output(local_path: str, output_key: str, content_type: str, size_bytes: int) -> None:
    """Publish validated bytes to their content-addressed key and confirm size."""
    if not object_exists(output_key):
        upload_from_path(local_path, output_key, content_type)
    if object_size(output_key) != size_bytes:
        raise ValueError("The provider output is not available in Vivid storage with the validated size.")


async def _build_thumbnail(local_media: Path, tmpdir: str, output_key: str, *, generation_id: str) -> dict | None:
    thumb_path = Path(tmpdir) / "thumb.jpg"
    try:
        await generate_thumbnail(str(local_media), str(thumb_path))
        thumb_key = f"{output_key}.thumb.jpg"
        await asyncio.to_thread(upload_from_path, str(thumb_path), thumb_key, "image/jpeg")
        if await asyncio.to_thread(object_exists, thumb_key):
            return {
                "object_key": thumb_key,
                "content_type": "image/jpeg",
                "size_bytes": thumb_path.stat().st_size,
            }
    except Exception as exc:  # noqa: BLE001 - a missing thumbnail must not fail the whole generation
        logger.warning("thumbnail_generation_failed", generation_id=generation_id, error=str(exc))
    return None


async def _recover_thumbnail(publication: dict, tmpdir: str, *, generation_id: str) -> dict | None:
    thumb_key = f"{publication['object_key']}.thumb.jpg"
    try:
        thumb_size = await asyncio.to_thread(object_size, thumb_key)
        if thumb_size is not None and thumb_size > 0:
            return {"object_key": thumb_key, "content_type": "image/jpeg", "size_bytes": thumb_size}
        local_media = Path(tmpdir) / "clip.mp4"
        await asyncio.to_thread(download_to_path, publication["object_key"], str(local_media))
        return await _build_thumbnail(local_media, tmpdir, publication["object_key"], generation_id=generation_id)
    except Exception as exc:  # noqa: BLE001 - a missing thumbnail must not fail the whole generation
        logger.warning("thumbnail_generation_failed", generation_id=generation_id, error=str(exc))
        return None


async def _prepare_published_output(
    session,
    row: Generation,
    *,
    content_type: str,
    is_video: bool,
    output_url: str | None,
    tmpdir: str,
) -> tuple[dict, dict | None]:
    """Acquire, validate, durably mark and publish the exact provider result.

    A completed publication at the content-addressed key is adopted across a
    worker restart without re-downloading from an expiring provider URL, while
    an interrupted publication re-acquires and must match the persisted
    validated identity before it can be published.
    """
    publication = _publication_from_metadata(row.metadata_json)
    if publication and await asyncio.to_thread(_stored_output_matches, publication):
        published = {**publication, "status": "published"}
        # Adopting an interrupted publication is still a publication: persist
        # the terminal marker so the row no longer claims only a validated
        # identity that no later reader would recognise as published.
        if (dict(row.metadata_json or {}).get("result_publication") or {}).get("status") != "published":
            row.metadata_json = {**dict(row.metadata_json or {}), "result_publication": published}
            await session.commit()
            await _ensure_system_context(session)
        thumbnail = (
            await _recover_thumbnail(published, tmpdir, generation_id=row.id) if is_video else None
        )
        return published, thumbnail
    if not output_url:
        raise ValueError("Provider output URL is missing.")

    local_media = Path(tmpdir) / ("clip.mp4" if is_video else "image.png")
    await _download(output_url, str(local_media))
    # `resolution` on text/image-to-video generations is the final output
    # target (420p/720p), not a provider generation knob. Normalize after
    # provider output so the selectable setting is true in the delivered file
    # even for provider-native models.
    if is_video and row.type in ("text_to_video", "image_to_video") and row.resolution in ("420p", "720p"):
        normalized_media = Path(tmpdir) / "normalized.mp4"
        await resize_video_to_output_resolution(
            str(local_media), str(normalized_media), resolution=row.resolution,
        )
        if normalized_media.exists():
            local_media = normalized_media

    digest, size_bytes = await asyncio.to_thread(_file_digest, str(local_media))
    if publication and (publication["sha256"] != digest or publication["size_bytes"] != size_bytes):
        raise ValueError("Provider output does not match the persisted validated result identity.")
    actual_duration_seconds = await _validate_provider_output(
        str(local_media), content_type, is_video=is_video,
    )
    output_key = publication.get("object_key") or _validated_output_key(row, digest, is_video=is_video)
    validated = {
        "status": "validated",
        "object_key": output_key,
        "content_type": content_type,
        "sha256": digest,
        "size_bytes": size_bytes,
        "duration_seconds": actual_duration_seconds,
    }
    # Persist the validated identity before storage I/O so a crash after the
    # upload can adopt the exact same immutable object instead of losing it.
    row.metadata_json = {**dict(row.metadata_json or {}), "result_publication": validated}
    await session.commit()
    await _ensure_system_context(session)
    await asyncio.to_thread(_publish_validated_output, str(local_media), output_key, content_type, size_bytes)
    published = {**validated, "status": "published"}
    row.metadata_json = {**dict(row.metadata_json or {}), "result_publication": published}
    thumbnail = None
    if is_video:
        thumbnail = await _build_thumbnail(local_media, tmpdir, output_key, generation_id=row.id)
    return published, thumbnail


async def submit_generation(ctx, generation_id: str) -> None:
    """Worker-side provider submission. Kept separate from finalization so
    provider calls are retried/observed independently from media processing."""
    from app.services.generation.service import GenerationService
    async with system_session() as session:
        await GenerationService(session).submit_queued(generation_id)


async def finalize_generation(ctx, generation_id: str) -> None:
    async with system_session() as session:
        repo = GenerationRepository(session)
        row = await repo.get_for_update(generation_id)
        if not row or GenerationStatus(row.status).is_terminal:
            return

        metadata = dict(row.metadata_json or {})
        output_url = metadata.get("provider_output_url")
        content_type = metadata.get("provider_content_type") or (
            "video/mp4" if "video" in row.type or row.type in ("avatar", "video_translation", "audio_replace") else "image/png"
        )
        if not output_url and not _publication_from_metadata(metadata):
            logger.error("finalize_missing_output_url", generation_id=generation_id)
            return

        is_video = content_type.startswith("video/")
        try:
            with tempfile.TemporaryDirectory() as tmpdir:
                publication, thumbnail = await _prepare_published_output(
                    session,
                    row,
                    content_type=content_type,
                    is_video=is_video,
                    output_url=output_url,
                    tmpdir=tmpdir,
                )

            # Re-lock and re-check after publication's durable marker commit.
            row = await repo.get_for_update(generation_id)
            if not row or GenerationStatus(row.status).is_terminal:
                return
            output_key = publication["object_key"]
            row.output_s3_key = output_key
            await register_stored_file(
                session,
                user_id=row.user_id,
                project_id=row.project_id,
                storage_key=output_key,
                category="generated",
                source_record_type="generation",
                source_record_id=row.id,
                content_type=content_type,
                size_bytes=publication["size_bytes"],
            )
            if thumbnail:
                row.thumbnail_s3_key = thumbnail["object_key"]
                await register_stored_file(
                    session,
                    user_id=row.user_id,
                    project_id=row.project_id,
                    storage_key=thumbnail["object_key"],
                    category="derivative",
                    source_record_type="generation_thumbnail",
                    source_record_id=row.id,
                    content_type=thumbnail["content_type"],
                    size_bytes=thumbnail["size_bytes"],
                )
            actual_duration_seconds = publication.get("duration_seconds")

            # Billing reconciliation (round 2): recompute the true cost
            # from the actual duration when it came in shorter than what
            # was reserved for, refunding the rest. Never charges MORE
            # than was reserved, regardless of what the probe says.
            row.credits_charged = row.credits_reserved
            # Provider APIs currently do not send invoice-confirmed per-call
            # costs. Track the successful attempt's best available estimate,
            # plus any failed-attempt runtime estimates, and label provenance.
            failed_attempt_cost = float((row.metadata_json or {}).get("failed_attempt_cost_estimate_usd_total", 0) or 0)
            final_cost_source = "catalog_estimate"
            final_attempt_cost = float(row.estimated_provider_cost_usd or 0)
            runtime_cost = (row.metadata_json or {}).get("provider_runtime_cost_estimate_usd")
            runtime_cost_source = (row.metadata_json or {}).get("provider_cost_source")
            if runtime_cost is not None and runtime_cost_source == "modal_runtime_estimate":
                final_attempt_cost = float(runtime_cost)
                final_cost_source = "modal_runtime_estimate"
            row.actual_provider_cost_usd = round(final_attempt_cost + failed_attempt_cost, 8)
            row.actual_cost_source = "mixed_estimates" if failed_attempt_cost > 0 else final_cost_source
            refund_amount = 0
            if actual_duration_seconds is not None and actual_duration_seconds > 0:
                try:
                    model = get_model(row.model_id)
                    # Runtime-based Modal costs are already estimated from
                    # the actual function runtime and must not be overwritten
                    # by an output-duration-only catalog calculation.
                    if final_cost_source == "modal_runtime_estimate":
                        actual_cost_usd = final_attempt_cost
                        actual_credits = calculate_credits(
                            actual_cost_usd, markup_multiplier=model.get("retail_multiplier")
                        )
                    else:
                        actual_cost_usd, actual_credits = estimate_reservation(model, duration_seconds=actual_duration_seconds, safety_margin=1.0)
                        final_attempt_cost = actual_cost_usd
                    row.actual_provider_cost_usd = round(final_attempt_cost + failed_attempt_cost, 8)
                    row.actual_cost_source = "mixed_estimates" if failed_attempt_cost > 0 else final_cost_source
                    if actual_credits > row.credits_reserved:
                        row.metadata_json = {
                            **(row.metadata_json or {}),
                            "billing_reconciliation": {
                                "status": "under_reserved",
                                "estimated_actual_credits": actual_credits,
                                "credits_charged": row.credits_reserved,
                                "uncovered_credits": actual_credits - row.credits_reserved,
                                "cost_source": row.actual_cost_source,
                            },
                        }
                    if actual_credits < row.credits_reserved:
                        refund_amount = row.credits_reserved - actual_credits
                        row.metadata_json = {
                            **(row.metadata_json or {}),
                            "billing_reconciliation": {
                                "status": "reconciled_refund",
                                "estimated_actual_credits": actual_credits,
                                "credits_charged": actual_credits,
                                "credits_refunded": refund_amount,
                                "cost_source": row.actual_cost_source,
                            },
                        }
                        row.credits_charged = actual_credits
                        row.actual_provider_cost_usd = round(final_attempt_cost + failed_attempt_cost, 8)
                        row.actual_cost_source = "mixed_estimates" if failed_attempt_cost > 0 else final_cost_source
                except Exception as exc:  # noqa: BLE001 - reconciliation is best-effort; fall back to full charge rather than fail finalize
                    logger.warning("billing_reconciliation_failed", generation_id=generation_id, error=str(exc))

            # Capture the actual charge and release the unused reservation in
            # the SAME transaction as the terminal status. Previously the row
            # was committed COMPLETED first and the refund happened after, so a
            # crash in between left a completed generation with unrefunded
            # credits and no reconciler would revisit it.
            if refund_amount > 0:
                await CreditService(session).refund(row.user_id, row.id, refund_amount, "Billing reconciliation: actual cost lower than reserved estimate")
                logger.info("generation_billing_reconciled", generation_id=generation_id, refunded=refund_amount)
            if row.production_id:
                from app.services.production.budget_service import ProductionBudgetService
                budget_service = ProductionBudgetService(session)
                await budget_service.record_charge(row.production_id, generation_id=row.id, amount=row.credits_charged)
                if refund_amount > 0:
                    await budget_service.record_refund(row.production_id, generation_id=row.id, amount=refund_amount)
            row.status = GenerationStatus.COMPLETED
            row.completed_at = datetime.now(timezone.utc)
            if row.shot_id and row.project_id:
                row.metadata_json = {
                    **(row.metadata_json or {}),
                    "production_progression": {
                        "status": "pending",
                        "outcome": "completed",
                        "shot_id": row.shot_id,
                    },
                }
            from app.services.generation.review_cases import resolve_cancellation_review_case
            await resolve_cancellation_review_case(
                session, row.id,
                case_id=((row.metadata_json or {}).get("cancellation") or {}).get("admin_review_case_id"),
                decision="provider_completed",
                evidence={"output_saved": bool(row.output_s3_key), "credits_charged": row.credits_charged},
            )
            await session.commit()
            await _ensure_system_context(session)

            await _mark_latest_attempt(
                session, row, status=GenerationAttemptStatus.SUCCEEDED,
                actual_cost_usd=float(final_attempt_cost),
                actual_cost_source=final_cost_source,
            )

            dispatch(GenerationCompleted.now(generation_id=row.id, user_id=row.user_id, credits_charged=row.credits_charged))
            logger.info("generation_finalized", generation_id=generation_id)

            if row.shot_id and row.project_id:
                await _advance_production_after_generation(session, row.id)

        except Exception as exc:  # noqa: BLE001 - any finalize failure must refund
            await session.rollback()
            await _fail_and_refund(session, generation_id, "MEDIA_FINALIZATION_FAILED", str(exc))


async def _advance_production_after_generation(session, generation_id: str) -> None:
    """gap-closure (0007): replaces round 2's
    `_mark_shot_completed_and_maybe_assemble` — a shot's Generation
    completing now notifies the real DAG scheduler for that shot's SCENE
    task (orchestration/scheduler.py::on_task_completed), which is what
    atomically evaluates VOICE/RENDER's readiness and enqueues them if
    they just became READY. `MovieService.maybe_assemble` (the old flat
    "last shot done -> assemble" trigger) no longer exists — this IS the
    trigger now, and it goes through the DAG, not a shot-count check."""
    from app.core.constants import GenerationStatus, ProductionTaskStatus, ShotStatus
    from app.models.generation import Generation
    from app.models.project import Shot
    from app.orchestration import dag, scheduler

    await _ensure_system_context(session)
    generation = (await session.execute(
        select(Generation)
        .where(Generation.id == generation_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )).scalar_one_or_none()
    if not generation or generation.status not in (
        GenerationStatus.COMPLETED, GenerationStatus.REFUNDED, GenerationStatus.FAILED,
    ):
        return
    progression = (generation.metadata_json or {}).get("production_progression") or {}
    project_id = generation.project_id
    shot_id = generation.shot_id
    if not project_id or not shot_id:
        return
    if progression.get("status") not in ("pending", "processing"):
        # Legacy terminal generations predate the durable marker. Recovery
        # adopts only ones whose shot or scene task is still unfinished.
        progression = {
            "status": "pending",
            "outcome": "completed" if generation.status == GenerationStatus.COMPLETED else "failed",
            "shot_id": shot_id,
        }
        generation.metadata_json = {
            **(generation.metadata_json or {}),
            "production_progression": progression,
        }

    succeeded = progression.get("outcome") == "completed"
    shot = await session.get(Shot, shot_id)
    if shot:
        if succeeded:
            shot.status = ShotStatus.COMPLETED
        elif shot.status != ShotStatus.COMPLETED:
            shot.status = ShotStatus.FAILED
        await session.commit()
        await _ensure_system_context(session)

    task = await dag.get_task_for_shot(session, shot_id)
    if task:
        if not ProductionTaskStatus(task.status).is_terminal:
            task.status = ProductionTaskStatus.COMPLETED if succeeded else ProductionTaskStatus.FAILED
            task.error = None if succeeded else generation.error_message or "Generation failed"
            task.completed_at = datetime.now(timezone.utc)
            await session.commit()
        await _ensure_system_context(session)
        await scheduler.on_task_completed(
            session,
            task.id,
            success=task.status == ProductionTaskStatus.COMPLETED,
            error=task.error,
        )

    # Persist completion only after task progression has been durably applied.
    # A crash before this commit replays the handoff; task READY->RUNNING locks
    # and idempotent production transitions prevent duplicate queue work.
    await _ensure_system_context(session)
    generation = (await session.execute(
        select(Generation)
        .where(Generation.id == generation_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )).scalar_one_or_none()
    if generation and generation.status in (
        GenerationStatus.COMPLETED, GenerationStatus.REFUNDED, GenerationStatus.FAILED,
    ):
        latest = dict(generation.metadata_json or {})
        current = dict(latest.get("production_progression") or {})
        if current.get("status") in ("pending", "processing"):
            current["status"] = "completed"
            latest["production_progression"] = current
            generation.metadata_json = latest
            await session.commit()


async def _mark_latest_attempt(session, generation: Generation, *, status: str, actual_cost_usd: float | None = None, actual_cost_source: str | None = None, error: str | None = None, failure_type: str | None = None) -> None:
    """gap-closure (0007): GenerationAttempt is additive audit history —
    services/generation/service.py creates one row per submission try;
    this updates the most recent one's outcome once it's known (finalize
    success/failure), rather than duplicating attempt-creation logic
    here."""
    from sqlalchemy import select

    from app.models.generation_attempt import GenerationAttempt

    await _ensure_system_context(session)
    attempt = (
        await session.execute(
            select(GenerationAttempt).where(GenerationAttempt.generation_id == generation.id)
            .order_by(GenerationAttempt.attempt_number.desc()).limit(1)
        )
    ).scalar_one_or_none()
    if not attempt:
        return
    attempt.status = status
    attempt.completed_at = datetime.now(timezone.utc)
    if actual_cost_usd is not None:
        attempt.actual_cost_usd = actual_cost_usd
    if actual_cost_source is not None:
        attempt.actual_cost_source = actual_cost_source
    if error:
        attempt.error = error[:2000]
    if failure_type:
        attempt.failure_type = failure_type
    await session.commit()


async def _download(url: str, local_path: str) -> None:
    limit = settings.max_upload_bytes
    if limit <= 0:
        raise ValueError("Provider media size limit must be positive.")
    if url.startswith("file://"):
        # Local reads are solely the packaged, non-production fake fixtures,
        # never an arbitrary path supplied in provider completion metadata.
        from app.services.providers.fake.client import _FIXTURES_DIR

        if settings.generation_provider != "fake" or settings.app_env not in {"test", "development"}:
            raise ValueError("Provider local media access is disabled.")
        source = Path(url[len("file://"):]).resolve()
        fixtures = {(_FIXTURES_DIR / name).resolve() for name in ("sample.png", "sample.mp4")}
        if source not in fixtures:
            raise ValueError("Provider media must use an approved fake fixture.")
        size = source.stat().st_size
        if size <= 0 or size > limit:
            raise ValueError("Provider media exceeds the size limit or is empty.")
        # Both endpoints are private job paths; bounded reads also cover a
        # changed source without trusting only the preliminary stat.
        created = False
        try:
            with source.open("rb") as src, open(local_path, "xb") as dest:
                created = True
                total = 0
                while chunk := src.read(min(65536, limit + 1)):
                    total += len(chunk)
                    if total > limit:
                        raise ValueError("Provider media exceeds the size limit.")
                    dest.write(chunk)
                if total != size:
                    raise ValueError("Provider media size changed during acquisition.")
        except BaseException:
            if created:
                Path(local_path).unlink(missing_ok=True)
            raise
        return
    if not url.startswith("https://"):
        raise ValueError("Provider media requires HTTPS.")
    try:
        async with httpx.AsyncClient(timeout=180) as client:
            async with client.stream("GET", url, headers={"Accept-Encoding": "identity"}) as response:
                response.raise_for_status()
                if response.headers.get("content-encoding", "identity").lower() != "identity":
                    raise ValueError("Provider media must use an unencoded byte representation.")
                declared = response.headers.get("content-length")
                if declared is not None and (
                    not declared.isascii() or not declared.isdecimal()
                    or not 0 < int(declared) <= limit
                ):
                    raise ValueError("Provider media declared size exceeds the size limit or is invalid.")
                created = False
                try:
                    with open(local_path, "xb") as f:
                        created = True
                        total = 0
                        async for chunk in response.aiter_bytes(min(65536, limit + 1)):
                            total += len(chunk)
                            if total > limit:
                                raise ValueError("Provider media exceeds the size limit.")
                            f.write(chunk)
                        if total == 0 or (declared is not None and total != int(declared)):
                            raise ValueError("Provider media size does not match the acquired bytes.")
                except BaseException:
                    if created:
                        Path(local_path).unlink(missing_ok=True)
                    raise
    except httpx.HTTPError:
        # Signed provider URLs must not escape through finalization logs/errors.
        raise ValueError("Provider media acquisition failed.") from None


async def _fail_and_refund(session, generation_id: str, error_code: str, error_message: str) -> None:
    await _ensure_system_context(session)
    repo = GenerationRepository(session)
    row = await repo.get_for_update(generation_id)
    if not row or GenerationStatus(row.status).is_terminal:
        return
    credits_service = CreditService(session)
    await credits_service.refund(row.user_id, row.id, row.credits_reserved, f"Refund: {error_code}")
    row.status = GenerationStatus.REFUNDED
    row.error_code = error_code
    row.error_message = error_message[:2000]
    row.failed_at = datetime.now(timezone.utc)
    if row.production_id:
        from app.services.production.budget_service import ProductionBudgetService
        await ProductionBudgetService(session).record_refund(
            row.production_id, generation_id=row.id, amount=row.credits_reserved,
        )
    if row.shot_id and row.project_id:
        row.metadata_json = {
            **(row.metadata_json or {}),
            "production_progression": {
                "status": "pending",
                "outcome": "failed",
                "shot_id": row.shot_id,
            },
        }
    await session.commit()

    await _mark_latest_attempt(session, row, status=GenerationAttemptStatus.FAILED, error=error_message, failure_type="finalization_failed")

    dispatch(GenerationFailed.now(generation_id=row.id, user_id=row.user_id, error_code=error_code, credits_refunded=row.credits_reserved))
    logger.warning("generation_finalize_failed", generation_id=generation_id, error_code=error_code)

    if row.shot_id and row.project_id:
        await _advance_production_after_generation(session, row.id)
