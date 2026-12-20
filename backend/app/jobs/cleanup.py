"""Scheduled housekeeping jobs — expired presigned-upload orphans, old
webhook_event rows, and preview retention. Run by scheduler/tasks.py, not by
user-triggered requests."""
import asyncio
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import delete, exists, func, or_, select

from app.core.config import settings
from app.core.constants import RenderJobStatus
from app.core.database import system_session
from app.core.logging import get_logger
from app.models.asset import Asset
from app.models.brand_kit import BrandKit
from app.models.export import ContentVariant, Export
from app.models.generation import Generation
from app.models.production_plan import ProductionPlanRecord
from app.models.production_settlement import ProductionSettlementCase, ProductionSettlementEvent
from app.models.project import Character, Project, Shot
from app.models.render_job import RenderJob
from app.models.stored_file import StoredFile
from app.models.temporary_upload import TemporaryUpload
from app.models.webhook_event import WebhookEvent
from app.services.production.settlement_service import (
    _add_event,
    _record_refund_failure,
    _set_session_scope,
    settle_full_refund,
)
from app.services.storage.s3 import delete_object, object_exists
from app.services.storage.upload_records import validated_upload_key

logger = get_logger(__name__)


async def process_due_production_settlements(*, limit: int = 50) -> int:
    """Start expired full refunds and retry persisted refunds on schedule.

    This is database-only: no provider, object-store, or email call is made.
    A case is locked and its user choice is committed before ledger settlement.
    """
    processed = 0
    async with system_session() as session:
        now = (await session.execute(select(func.now()))).scalar_one()
        day_3_reminder_missing = ~exists(
            select(ProductionSettlementEvent.id).where(
                ProductionSettlementEvent.case_id == ProductionSettlementCase.id,
                ProductionSettlementEvent.action == "user_reminder_day_3",
            )
        )
        day_6_reminder_missing = ~exists(
            select(ProductionSettlementEvent.id).where(
                ProductionSettlementEvent.case_id == ProductionSettlementCase.id,
                ProductionSettlementEvent.action == "user_reminder_day_6",
            )
        )
        reminder_due = (
            (ProductionSettlementCase.status == "awaiting_user_choice")
            & (ProductionSettlementCase.prompt_saved_at <= now - timedelta(days=3))
            & (
                day_3_reminder_missing
                | (
                    (ProductionSettlementCase.prompt_saved_at <= now - timedelta(days=6))
                    & day_6_reminder_missing
                )
            )
        )
        eligible = or_(
            (ProductionSettlementCase.status == "awaiting_user_choice") &
            (ProductionSettlementCase.response_deadline <= now),
            (ProductionSettlementCase.status == "refund_processing") &
            (
                ProductionSettlementCase.next_refund_retry_at.is_(None)
                | (ProductionSettlementCase.next_refund_retry_at <= now)
            ),
            reminder_due,
        )
        case_ids = (await session.execute(
            select(ProductionSettlementCase.id)
            .where(
                eligible
            )
            .order_by(ProductionSettlementCase.response_deadline.asc())
            .limit(limit)
        )).scalars().all()

        for case_id in case_ids:
            # Commits below release row locks and may expire ORM objects.
            # Re-select each candidate under its own lock before acting, so a
            # prior settlement cannot leave stale objects or unlocked rows in
            # the remainder of this batch.
            case = (await session.execute(
                select(ProductionSettlementCase)
                .where(ProductionSettlementCase.id == case_id, eligible)
                .with_for_update(skip_locked=True)
            )).scalar_one_or_none()
            if case is None:
                continue
            await _set_session_scope(session, user_id=None, system=True)
            if case.status == "awaiting_user_choice" and case.response_deadline > now:
                existing_reminders = set((await session.execute(
                    select(ProductionSettlementEvent.action).where(
                        ProductionSettlementEvent.case_id == case.id,
                        ProductionSettlementEvent.action.in_(("user_reminder_day_3", "user_reminder_day_6")),
                    )
                )).scalars().all())
                age = now - case.prompt_saved_at
                for day, action in ((3, "user_reminder_day_3"), (6, "user_reminder_day_6")):
                    if age >= timedelta(days=day) and action not in existing_reminders:
                        _add_event(
                            session, case, actor_id="system", actor_role="system", action=action,
                            details={"response_deadline": case.response_deadline.isoformat()},
                        )
                if age >= timedelta(days=3) and not {"user_reminder_day_3", "user_reminder_day_6"}.issubset(existing_reminders):
                    await session.commit()
                    processed += 1
                else:
                    # Commit the row lock without expiring other locked cases;
                    # SessionLocal uses expire_on_commit=False in the worker.
                    await session.commit()
                continue
            if case.status == "awaiting_user_choice":
                case.status = "refund_processing"
                case.user_decision = "automatic_full_refund_after_expiry"
                case.user_decision_at = now
                case.refund_started_at = now
                case.refund_attempts = 1
                case.next_refund_retry_at = now
                _add_event(
                    session, case, actor_id="system", actor_role="system",
                    action="offer_expired_refund_started",
                    details={"deadline": case.response_deadline.isoformat()},
                )
            else:
                started = case.refund_started_at or now
                if now - started >= timedelta(minutes=15):
                    case.status = "escalated"
                    case.escalated_at = now
                    case.next_refund_retry_at = None
                    _add_event(
                        session, case, actor_id="system", actor_role="system",
                        action="refund_escalated",
                        details={"attempts": case.refund_attempts, "reason": "retry_window_elapsed"},
                    )
                    await session.commit()
                    processed += 1
                    continue
                # The first attempt happened synchronously when the user chose
                # refund. This is the next scheduled attempt (2, then 3, then 4).
                case.refund_attempts += 1
                _add_event(
                    session, case, actor_id="system", actor_role="system",
                    action="refund_retry_started", details={"attempt": case.refund_attempts},
                )
            case_ids = [(case.id, case.user_id)]
            await session.commit()

            for case_id, user_id in case_ids:
                try:
                    await settle_full_refund(session, case_id=case_id, system=True)
                except Exception as exc:  # noqa: BLE001 - durable state is retried/escalated
                    await _record_refund_failure(session, case_id=case_id, user_id=None, error=exc)
                processed += 1
    return processed


async def purge_old_webhook_events(retention_days: int = 30) -> int:
    cutoff = datetime.now(UTC) - timedelta(days=retention_days)
    async with system_session() as session:
        result = await session.execute(delete(WebhookEvent).where(WebhookEvent.received_at < cutoff))
        await session.commit()
        return result.rowcount or 0


async def purge_old_previews(*, keep_per_project: int = 3, retention_days: int = 7) -> int:
    """Delete preview artefacts outside the retention window.

    Keeps the newest `keep_per_project` previews per project and anything newer
    than `retention_days`. Only keys under `previews/{owner}/` are ever removed;
    the job row stays for observability but its output key is cleared after the
    object is confirmed deleted (or already absent).
    """
    cutoff = datetime.now(UTC) - timedelta(days=retention_days)
    deleted = 0
    async with system_session() as session:
        rows = (
            await session.execute(
                select(RenderJob)
                .where(RenderJob.render_purpose == "preview")
                .order_by(RenderJob.project_id, RenderJob.created_at.desc())
            )
        ).scalars().all()
        by_project: dict[str, list[RenderJob]] = defaultdict(list)
        for row in rows:
            by_project[row.project_id].append(row)

        for project_rows in by_project.values():
            for index, row in enumerate(project_rows):
                key = row.output_s3_key
                orphaned_superseded_preview = False
                if (
                    not key
                    and row.status == RenderJobStatus.FAILED
                    and row.error
                    and row.error.startswith("The project or timeline changed during")
                    and isinstance(row.manifest_json, dict)
                    and not row.manifest_json.get("superseded_output_discarded")
                ):
                    candidate = row.manifest_json.get("output_s3_key")
                    expected = (
                        f"previews/{row.user_id}/projects/{row.project_id}/"
                        f"preview_r{row.timeline_revision}_{row.id}.mp4"
                        if row.timeline_revision is not None
                        else None
                    )
                    if candidate == expected:
                        key = candidate
                        orphaned_superseded_preview = True
                if not key:
                    continue
                if not orphaned_superseded_preview and index < keep_per_project:
                    continue
                if (
                    not orphaned_superseded_preview
                    and row.created_at is not None
                    and row.created_at > cutoff
                ):
                    continue
                if not key.startswith(f"previews/{row.user_id}/"):
                    logger.warning(
                        "preview_cleanup_foreign_key_skipped",
                        render_job_id=row.id,
                    )
                    continue
                try:
                    # boto3 is synchronous; deleting inline stalled the API
                    # process's event loop once per artefact.
                    await asyncio.to_thread(delete_object, key)
                except Exception as exc:  # noqa: BLE001 - retry next sweep
                    logger.warning(
                        "preview_cleanup_delete_failed",
                        render_job_id=row.id,
                        error=str(exc),
                    )
                    continue
                row.output_s3_key = None
                if orphaned_superseded_preview:
                    row.manifest_json = {
                        **(row.manifest_json or {}),
                        "superseded_output_discarded": True,
                    }
                deleted += 1
        await session.commit()
    return deleted


def _json_contains(value, needle: str) -> bool:
    if isinstance(value, str):
        return value == needle
    if isinstance(value, dict):
        return any(_json_contains(item, needle) for item in value.values())
    if isinstance(value, list):
        return any(_json_contains(item, needle) for item in value)
    return False


def _media_reference_queries(key: str):
    """Every domain row that must keep an object alive, keyed on its storage key."""
    return (
        select(Asset.id).where(Asset.s3_key == key),
        select(Generation.id).where(or_(
            Generation.input_s3_key == key,
            Generation.secondary_input_s3_key == key,
            Generation.output_s3_key == key,
            Generation.thumbnail_s3_key == key,
        )),
        select(Project.id).where(Project.output_s3_key == key),
        select(Shot.id).where(or_(Shot.reference_frame_s3_key == key, Shot.reference_image_s3_key == key)),
        select(BrandKit.id).where(or_(
            BrandKit.logo_s3_key == key,
            BrandKit.watermark_s3_key == key,
            BrandKit.default_music_s3_key == key,
        )),
        select(RenderJob.id).where(RenderJob.output_s3_key == key),
        select(ContentVariant.id).where(ContentVariant.s3_key == key),
        select(Export.id).where(Export.s3_key == key),
    )


async def _stored_file_is_referenced(session, key: str) -> bool:
    """Whether any live project, generation, render or kit still uses this key."""
    for stmt in _media_reference_queries(key):
        if (await session.execute(stmt.limit(1))).scalar_one_or_none() is not None:
            return True

    character_refs = (await session.execute(select(Character.reference_s3_keys))).scalars().all()
    if any(_json_contains(refs, key) for refs in character_refs):
        return True
    plans = (await session.execute(
        select(ProductionPlanRecord.director_input, ProductionPlanRecord.plan_json)
    )).all()
    return any(_json_contains(value, key) for row in plans for value in row)


async def _temporary_upload_is_referenced(session, upload: TemporaryUpload, *, key: str | None = None) -> bool:
    return await _stored_file_is_referenced(session, key or upload.object_key)


def _owned_direct_upload_key(upload: TemporaryUpload, key: str) -> bool:
    prefix = (
        f"{settings.s3_input_prefix.rstrip('/')}/{upload.user_id}/direct/"
        f"{upload.purpose}/"
    )
    return key.startswith(prefix) and ".." not in key.split("/")


def _owned_validated_upload_key(upload: TemporaryUpload) -> bool:
    """Require the immutable object key to match its persisted upload record."""
    digest = upload.validated_sha256
    if (
        upload.status != "validated"
        or not isinstance(digest, str)
        or len(digest) != 64
        or any(character not in "0123456789abcdef" for character in digest.lower())
        or (
            upload.source_object_key is not None
            and not _owned_direct_upload_key(upload, upload.source_object_key)
        )
    ):
        return False
    expected = validated_upload_key(
        input_prefix=settings.s3_input_prefix,
        user_id=upload.user_id,
        purpose=upload.purpose,
        upload_id=upload.id,
        sha256=digest,
        extension=Path(upload.object_key).suffix or ".upload",
    )
    return upload.object_key == expected


async def purge_expired_temporary_uploads(*, limit: int = 100) -> int:
    """Delete expired, unreferenced direct uploads after checking every owner.

    Rows ever attached to a project remain user-controlled. A storage or DB
    uncertainty preserves the row/object so a later sweep can retry safely.
    """
    cutoff = datetime.now(UTC)
    deleted = 0
    allowed_statuses = ("reserved", "validated", "invalid", "failed", "expired")
    async with system_session() as session:
        # A validated upload's user-writable presigned source is never used
        # downstream. Remove that mutable staging object after expiry, even if
        # the immutable verified object has since been attached to a project.
        pinned_sources = (await session.execute(
            select(TemporaryUpload)
            .where(
                TemporaryUpload.source_object_key.is_not(None),
                TemporaryUpload.expires_at <= cutoff,
            )
            .order_by(TemporaryUpload.expires_at.asc())
            .limit(limit)
            .with_for_update(skip_locked=True)
        )).scalars().all()
        for row in pinned_sources:
            source_key = row.source_object_key
            if not source_key or not _owned_direct_upload_key(row, source_key):
                logger.warning("temporary_upload_source_outside_owned_prefix", upload_id=row.id)
                continue
            if not source_key or await _temporary_upload_is_referenced(session, row, key=source_key):
                continue
            try:
                exists = await asyncio.to_thread(object_exists, source_key)
                if exists:
                    await asyncio.to_thread(delete_object, source_key)
                    exists = await asyncio.to_thread(object_exists, source_key)
                if exists:
                    continue
            except Exception as exc:  # noqa: BLE001 - keep source reference for retry
                logger.warning("temporary_upload_source_cleanup_deferred", upload_id=row.id, error=type(exc).__name__)
                continue
            row.source_object_key = None
            deleted += 1

        rows = (await session.execute(
            select(TemporaryUpload)
            .where(
                TemporaryUpload.expires_at <= cutoff,
                TemporaryUpload.status.in_(allowed_statuses),
                TemporaryUpload.attached_at.is_(None),
                TemporaryUpload.attached_project_id.is_(None),
            )
            .order_by(TemporaryUpload.expires_at.asc())
            .limit(limit)
            .with_for_update(skip_locked=True)
        )).scalars().all()

        for row in rows:
            if row.status == "validated" and row.object_key.startswith(
                f"{settings.s3_input_prefix.rstrip('/')}/{row.user_id}/verified/"
            ):
                identity_is_owned = _owned_validated_upload_key(row)
            else:
                # Legacy direct-upload records are still safe to retire when
                # the key is record-bound to this user's direct purpose path.
                identity_is_owned = _owned_direct_upload_key(row, row.object_key)
            if not identity_is_owned:
                row.status = "reference_review"
                continue
            try:
                if await _temporary_upload_is_referenced(session, row):
                    row.status = "referenced"
                    continue
                exists = await asyncio.to_thread(object_exists, row.object_key)
                if exists:
                    await asyncio.to_thread(delete_object, row.object_key)
                    exists = await asyncio.to_thread(object_exists, row.object_key)
                if exists:
                    logger.warning("temporary_upload_delete_unconfirmed", upload_id=row.id)
                    continue
            except Exception as exc:  # noqa: BLE001 - preserve and retry on the next sweep
                logger.warning("temporary_upload_cleanup_deferred", upload_id=row.id, error=type(exc).__name__)
                continue
            row.status = "deleted"
            deleted += 1
        await session.commit()
    return deleted


async def purge_expired_trashed_files(*, limit: int = 100) -> int:
    """Permanently delete stored files whose 30-day recovery window has closed.

    Deletion intent is committed before storage I/O so an interruption leaves a
    resumable ``deletion_pending`` row instead of an unreferenced orphan. A key
    still referenced by a project, generation, render or kit is never removed.
    """
    from app.services.storage.lifecycle import permanent_delete_transition

    cutoff = datetime.now(UTC)
    purged = 0
    async with system_session() as session:
        rows = (await session.execute(
            select(StoredFile)
            .where(
                StoredFile.status.in_(("trashed", "deletion_pending")),
                StoredFile.retention_until.is_not(None),
                StoredFile.retention_until <= cutoff,
            )
            .order_by(StoredFile.retention_until.asc())
            .limit(limit)
            .with_for_update(skip_locked=True)
        )).scalars().all()

        for row in rows:
            if row.status not in {"trashed", "deletion_pending"}:
                continue
            key = row.storage_key
            if await _stored_file_is_referenced(session, key):
                logger.warning("stored_file_delete_preserved_reference", file_id=row.id)
                continue
            try:
                permanent_delete_transition(row)
            except Exception as exc:  # noqa: BLE001 - keep the row for the next sweep
                logger.warning("stored_file_delete_not_eligible", file_id=row.id, error=type(exc).__name__)
                continue
            await session.commit()
            try:
                exists = await asyncio.to_thread(object_exists, key)
                if exists:
                    await asyncio.to_thread(delete_object, key)
                    exists = await asyncio.to_thread(object_exists, key)
                if exists:
                    logger.warning("stored_file_delete_unconfirmed", file_id=row.id)
                    continue
            except Exception as exc:  # noqa: BLE001 - preserve and retry on the next sweep
                logger.warning("stored_file_cleanup_deferred", file_id=row.id, error=type(exc).__name__)
                continue
            row.status = "deleted"
            row.deleted_at = datetime.now(UTC)
            purged += 1
            await session.commit()
    return purged


async def recover_interrupted_render_jobs(*, limit: int = 50) -> int:
    """Fail renders whose worker died, so a job never reports progress forever.

    ARQ stops a job at its timeout and retries it, so this only touches rows
    that stayed non-terminal well past a full retry cycle. A failed master
    render leaves the previous master export and its playable project intact;
    only a project with no export at all is marked failed.
    """
    from app.core.constants import ProductionTaskStatus, ProjectStatus
    from app.models.production_task import ProductionTask
    from app.orchestration import scheduler as dag_scheduler
    from app.services.editor import render_state

    deadline = render_state.interrupted_render_deadline_seconds(settings.movie_assembly_max_seconds)
    now = datetime.now(UTC)
    cutoff = now - timedelta(seconds=deadline)
    recovered = 0
    async with system_session() as session:
        jobs = (await session.execute(
            select(RenderJob)
            .where(
                RenderJob.status.in_(tuple(render_state.ACTIVE_STATUSES)),
                RenderJob.started_at.is_not(None),
                RenderJob.started_at <= cutoff,
            )
            .order_by(RenderJob.started_at.asc())
            .limit(limit)
            .with_for_update(skip_locked=True)
        )).scalars().all()

        for job in jobs:
            job_id = job.id
            job.status = RenderJobStatus.FAILED
            job.error = "render_interrupted"
            job.current_step = "interrupted"
            job.completed_at = now
            task_id = None
            task = (await session.execute(
                select(ProductionTask).where(
                    ProductionTask.render_job_id == job_id,
                    ProductionTask.status == ProductionTaskStatus.RUNNING,
                ).limit(1)
            )).scalar_one_or_none()
            if task is not None:
                task.status = ProductionTaskStatus.FAILED
                task.error = "The render was interrupted before it finished."
                task.completed_at = now
                task_id = task.id
            if job.render_purpose == render_state.MASTER_PURPOSE:
                project = await session.get(Project, job.project_id)
                if project is not None and not project.output_s3_key:
                    project.status = ProjectStatus.FAILED
                    project.error_message = "The export was interrupted. Run it again to create the video."
            await session.commit()
            recovered += 1
            logger.warning("render_job_interrupted", render_job_id=job_id, task_id=task_id)
            if task_id:
                await dag_scheduler.on_task_completed(
                    session, task_id, success=False,
                    error="The render was interrupted before it finished.",
                )
    return recovered
