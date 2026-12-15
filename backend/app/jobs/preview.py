"""Preview renders (docs/EDITOR_AND_ASSET_LIBRARY_PLAN.md 6.7).

Approximate, capped, low-resolution renders of the current editor timeline.
They reuse the exact master pipeline (`orchestration/render_manifest_builder.py`
+ `services/media/renderer.py`) but are strictly isolated:

- only their own `RenderJob` row is written;
- `Project.output_s3_key`, status, master `Asset`, budget, and credits are
  never touched (see `services/editor/render_state.preview_may_mutate_project`);
- the output key lives under `previews/{uid}/` and is immutable per job;
- the job is capped at `settings.preview_render_max_seconds` and records
  `truncated` in its manifest so the API/UI can say so honestly.

The API creates the `RenderJob` and enqueues this job. A queued/running preview
is single-flight per project (checked in the router and pinned by the ARQ job
id), so two concurrent requests cannot queue unbounded renders.
"""
from __future__ import annotations

import asyncio
from datetime import UTC, datetime

from botocore.exceptions import ConnectionError as BotoConnectionError
from botocore.exceptions import NoCredentialsError
from sqlalchemy import select, text

from app.core.config import settings
from app.core.constants import RenderJobStatus
from app.core.database import system_session
from app.core.exceptions import StorageUnavailableError
from app.core.logging import get_logger
from app.models.production import Production
from app.models.project import Project, Shot
from app.models.render_job import RenderJob
from app.orchestration import render_manifest_builder
from app.orchestration.executor import load_plan_record
from app.orchestration.production_plan import ProductionPlan
from app.services.editor import render_state
from app.services.editor import snapshot as editor_snapshot
from app.services.media.renderer import render as render_manifest_to_file
from app.services.storage.inventory import register_stored_file
from app.services.storage.s3 import delete_object, object_exists, object_size

logger = get_logger(__name__)


def _preview_snapshot_matches(
    render_job: RenderJob, project: Project, shots: list[Shot]
) -> bool:
    if not render_job.production_id or project.current_production_id != render_job.production_id:
        return False
    return render_state.preview_snapshot_is_current(
        requested_revision=render_job.timeline_revision,
        requested_shot_versions=render_job.shot_versions_json,
        current_revision=editor_snapshot.timeline_revision(project),
        current_shot_versions=editor_snapshot.shot_versions(shots),
    )


def _reject_superseded_preview(
    render_job: RenderJob, project: Project, shots: list[Shot], *, when: str
) -> bool:
    """Fail a queued/running preview if its accepted editor snapshot changed."""
    if _preview_snapshot_matches(render_job, project, shots):
        return False
    _fail_render_job(
        render_job,
        f"The project or timeline changed {when} preview rendering. Save and request a new preview.",
    )
    return True


def _fail_render_job(render_job: RenderJob, error: str) -> None:
    render_job.status = RenderJobStatus.FAILED
    render_job.error = error[:2000]
    render_job.current_step = "failed"
    render_job.completed_at = datetime.now(UTC)


def _expected_preview_output_key(render_job: RenderJob) -> str | None:
    if render_job.timeline_revision is None:
        return None
    return (
        f"previews/{render_job.user_id}/projects/{render_job.project_id}/"
        f"preview_r{render_job.timeline_revision}_{render_job.id}.mp4"
    )


async def _discard_superseded_preview_output(
    render_job: RenderJob, output_key: str
) -> bool:
    """Delete only this job's expected preview object; DB state is already committed."""
    if output_key != _expected_preview_output_key(render_job):
        logger.warning(
            "preview_superseded_output_key_mismatch",
            render_job_id=render_job.id,
        )
        return False
    try:
        await asyncio.to_thread(delete_object, output_key)
        return True
    except Exception as exc:  # noqa: BLE001 - scheduled cleanup can retry from manifest
        logger.warning(
            "preview_superseded_output_cleanup_failed",
            render_job_id=render_job.id,
            error=type(exc).__name__,
        )
        return False


def _is_confirmed_transient_failure(error: Exception) -> bool:
    """Retry only clear transport interruptions, never invalid media/config."""
    if isinstance(error, (TimeoutError, ConnectionError)):
        return True
    cause = error.__cause__
    return (
        isinstance(error, StorageUnavailableError)
        and isinstance(cause, BotoConnectionError)
        and not isinstance(cause, NoCredentialsError)
    )


async def _ensure_preview_available(output_key: str) -> None:
    """Confirm the rendered preview is readable from Vivid storage."""
    if not await asyncio.to_thread(object_exists, output_key):
        raise StorageUnavailableError(
            "The preview output is not available in Vivid storage, so it was not marked complete."
        )


async def run_preview_render(ctx, render_job_id: str) -> None:
    async with system_session() as session:
        render_job = await session.get(RenderJob, render_job_id)
        if render_job is None:
            logger.error("preview_render_job_missing", render_job_id=render_job_id)
            return
        if render_job.render_purpose != render_state.PREVIEW_PURPOSE:
            logger.warning(
                "preview_render_wrong_purpose",
                render_job_id=render_job_id, purpose=render_job.render_purpose,
            )
            return
        if render_state.is_terminal(render_job.status):
            return

        project = await session.get(Project, render_job.project_id)
        if project is None:
            _fail_render_job(render_job, "Project not found")
            await session.commit()
            return
        production = (
            await session.get(Production, project.current_production_id)
            if project.current_production_id else None
        )
        if production is None or production.project_id != project.id:
            _fail_render_job(render_job, "No production is available to preview")
            await session.commit()
            return

        plan_record = await load_plan_record(session, production.id)
        if plan_record is None:
            _fail_render_job(render_job, "No approved production plan is available to preview")
            await session.commit()
            return
        plan = ProductionPlan.model_validate(plan_record.plan_json)

        # The API captured the request-time snapshot. If edits superseded it
        # while queued, reject the job instead of rendering newer edits under
        # an older preview request.
        project_shots = (
            await session.execute(select(Shot).where(Shot.project_id == project.id))
        ).scalars().all()
        if _reject_superseded_preview(
            render_job, project, project_shots, when="before"
        ):
            await session.commit()
            return
        render_job.catalog_version = editor_snapshot.asset_catalog_version()
        render_job.status = RenderJobStatus.PREPARING
        render_job.current_step = "preparing"
        render_job.progress_percent = 10
        render_job.started_at = render_job.started_at or datetime.now(UTC)
        render_job.error = None
        await session.commit()

        try:
            manifest = await render_manifest_builder.assemble_manifest_from_tasks(
                session, production, plan,
                render_purpose="preview",
                render_job_id=render_job.id,
                preview_max_seconds=settings.preview_render_max_seconds,
            )
            if not manifest.video_tracks:
                raise RuntimeError("No scene produced a completed clip to preview")

            render_job.manifest_json = manifest.model_dump(mode="json")
            render_job.status = RenderJobStatus.RENDERING
            render_job.current_step = "rendering"
            render_job.progress_percent = 40
            await session.commit()

            output_key = await render_manifest_to_file(manifest)
            await _ensure_preview_available(output_key)
            try:
                output_size = await asyncio.to_thread(object_size, output_key)
            except Exception:  # noqa: BLE001 - retain the usable preview and reconcile its size later
                output_size = None
            # Edits may also land while FFmpeg is running. Do not mark an
            # output as the requested preview or add it to user-visible storage
            # if its source revision changed.
            preview_project_id = project.id
            project = (
                await session.execute(
                    select(Project)
                    .where(Project.id == preview_project_id)
                    .with_for_update()
                    .execution_options(populate_existing=True)
                )
            ).scalar_one_or_none()
            if project is None:
                _fail_render_job(render_job, "The project is no longer available for preview rendering.")
                await session.commit()
                return
            current_shots = (
                await session.execute(
                    select(Shot)
                    .where(Shot.project_id == project.id)
                    .with_for_update()
                    .execution_options(populate_existing=True)
                )
            ).scalars().all()
            if _reject_superseded_preview(
                render_job, project, current_shots, when="during"
            ):
                await session.commit()
                if await _discard_superseded_preview_output(render_job, output_key):
                    render_job.manifest_json = {
                        **(render_job.manifest_json or {}),
                        "superseded_output_discarded": True,
                    }
                    await session.commit()
                return
            duration_seconds = (
                manifest.target_duration_seconds
                if manifest.target_duration_seconds is not None
                else sum(float(track.duration_seconds or 0.0) for track in manifest.video_tracks)
            )
            await register_stored_file(
                session,
                user_id=project.user_id,
                project_id=project.id,
                storage_key=output_key,
                category="preview",
                source_record_type="render_job",
                source_record_id=render_job.id,
                content_type="video/mp4",
                size_bytes=output_size,
            )

            render_job.status = RenderJobStatus.COMPLETED
            render_job.current_step = "completed"
            render_job.progress_percent = 100
            render_job.output_s3_key = output_key
            render_job.duration_seconds = duration_seconds
            render_job.error = None
            render_job.completed_at = datetime.now(UTC)
            await session.commit()
            logger.info(
                "preview_render_completed",
                render_job_id=render_job.id, project_id=project.id,
                truncated=manifest.truncated, duration_seconds=duration_seconds,
            )
        except Exception as exc:  # noqa: BLE001 - previews never fail a production
            await session.rollback()
            await session.execute(text("SELECT set_config('app.is_system_context', 'true', true)"))
            render_job = await session.get(RenderJob, render_job_id)
            if render_job is not None:
                if render_job.attempt == 1 and _is_confirmed_transient_failure(exc):
                    render_job.attempt = 2
                    render_job.status = RenderJobStatus.QUEUED
                    render_job.current_step = "retry_queued"
                    render_job.error = "A temporary connection problem stopped the preview. One retry is queued."
                    render_job.completed_at = None
                    await session.commit()
                    try:
                        from app.jobs.queue import enqueue_preview_render
                        await enqueue_preview_render(render_job.id, attempt=2)
                        logger.info("preview_transient_retry_queued", render_job_id=render_job.id, attempt=2)
                        return
                    except Exception as enqueue_error:  # noqa: BLE001 - do not silently lose the retry
                        await session.rollback()
                        await session.execute(text("SELECT set_config('app.is_system_context', 'true', true)"))
                        render_job = await session.get(RenderJob, render_job_id)
                        if render_job is not None:
                            _fail_render_job(render_job, "The preview retry could not be queued. Try again later.")
                            await session.commit()
                        logger.error("preview_transient_retry_enqueue_failed", render_job_id=render_job_id, error=type(enqueue_error).__name__)
                        return
                _fail_render_job(render_job, "The preview could not be completed. Review the media and try again.")
                await session.commit()
            logger.error("preview_render_failed", render_job_id=render_job_id, error=type(exc).__name__)
