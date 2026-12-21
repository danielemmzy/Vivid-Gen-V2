"""AI Director planning as a reusable, background-able unit of work.

`POST /projects/{id}/plan` used to be the only way to plan: one HTTP request
held open for the entire Director call (measured 9.8s-48.7s locally with the
free OpenRouter chain). This module holds the parts both call paths need so
they cannot drift:

  * `PlanRequest` — the exact accepted request body.
  * `run_plan(...)` — entitlement preflight, Director call, plan persistence.
    Called synchronously by the legacy endpoint and by the ARQ job.
  * `start_planning_job(...)` — records a durable job row and enqueues it,
    reusing an already-queued/running job for the project instead of paying
    for a second Director call.
  * `load_planning_job(...)` — the status read, which also self-heals a job
    whose worker died (see `_fail_if_stale`).

Nothing here spends credits or creates shots. Approval
(`POST /approve-plan`) remains the step that creates them.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.constants import PlanningJobStatus, ProjectStatus
from app.core.exceptions import IdempotencyConflictError, InvalidGenerationParamsError, VividGenError
from app.core.logging import get_logger
from app.models.planning_job import PlanningJob
from app.models.project import Project
from app.orchestration import executor
from app.orchestration.planner import create_production_plan
from app.services.movie.service import MovieService

logger = get_logger(__name__)


class PlanRequest(BaseModel):
    """Same contract the synchronous endpoint has always accepted."""

    prompt: str = Field(min_length=1, max_length=5000)
    project_type: str = "video"
    duration_seconds: int | None = Field(default=None, ge=5, le=600)
    aspect_ratio: str | None = None
    resolution: str | None = Field(default=None, pattern=r"^(420p|720p|1080p|1440p)$")
    quality_mode: Literal["low", "medium", "high", "fast", "balanced", "best"] | None = None
    model_id: str | None = None
    target_platform: str | None = None
    style: str | None = None
    audience: str | None = None
    language: str = "en"
    source_facts: str | None = Field(default=None, max_length=20000)


def assert_same_planning_intent(existing_request: dict[str, Any] | None, request: PlanRequest) -> None:
    """Prevent a different brief from being reported as an accepted retry."""
    if existing_request != request.model_dump(mode="json"):
        raise IdempotencyConflictError(
            "A different Director request is already active for this project. Wait for it to finish before starting another.",
        )


class PlanningJobError(VividGenError):
    http_status = 503
    code = "PLANNING_QUEUE_UNAVAILABLE"


# Statuses a project can be re-planned from. Everything else is either
# terminal, already producing, or cancelled — planning then would either be
# meaningless or race the DAG's own state machine.
PLANNABLE_STATUSES = {
    ProjectStatus.DRAFT,
    ProjectStatus.PLANNING,
    ProjectStatus.FAILED,
    ProjectStatus.AWAITING_APPROVAL,
}


async def run_plan(
    session: AsyncSession,
    *,
    user_id: str,
    project: Project,
    request: PlanRequest,
):
    """Run the Director and persist the resulting Production.

    Entitlement preflight happens BEFORE the model call, exactly as the
    synchronous endpoint did: a plan this user may not build must not burn a
    model round-trip or leave an orphan `planning` project behind. Credit
    first: this checks the per-item duration cap and premium-model access
    only, never a monthly seconds allowance.
    """
    from app.services.entitlements import enforce_project_entitlement, require_model_access

    if request.duration_seconds is not None:
        await enforce_project_entitlement(session, user_id, request.duration_seconds)
    if request.model_id:
        from app.services.providers.fal.catalog import get_model

        await require_model_access(session, user_id, get_model(request.model_id))

    metadata = dict(project.metadata_json or {})
    metadata["preview_started"] = False
    project.metadata_json = metadata
    project.status = ProjectStatus.PLANNING
    project.error_message = None
    await session.commit()

    existing_characters = await MovieService(session).repo.list_characters(project.id)
    plan = await create_production_plan(
        prompt=request.prompt,
        project_type=request.project_type,
        duration_seconds=request.duration_seconds,
        aspect_ratio=request.aspect_ratio,
        target_platform=request.target_platform,
        style=request.style,
        audience=request.audience,
        language=request.language,
        source_facts=request.source_facts,
        existing_characters=[{"id": c.id, "name": c.name} for c in existing_characters],
    )
    # Preserve delivery settings chosen in the creation UI in the persisted
    # editable plan.
    if request.resolution:
        plan.resolution = request.resolution
    if request.quality_mode:
        plan.quality_mode = request.quality_mode

    return await executor.create_production_for_plan(
        session, user_id, project, plan, director_input=request.model_dump()
    )


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _seconds_since(start: datetime | None, end: datetime | None = None) -> float | None:
    if start is None:
        return None
    finish = end or _now()
    if start.tzinfo is None:  # defensive: a row written before timezone awareness
        start = start.replace(tzinfo=timezone.utc)
    return max(0.0, round((finish - start).total_seconds(), 1))


async def latest_planning_job(session: AsyncSession, project_id: str) -> PlanningJob | None:
    return (
        await session.execute(
            select(PlanningJob)
            .where(PlanningJob.project_id == project_id)
            .order_by(PlanningJob.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


async def active_planning_job(session: AsyncSession, project_id: str) -> PlanningJob | None:
    return (
        await session.execute(
            select(PlanningJob)
            .where(
                PlanningJob.project_id == project_id,
                PlanningJob.status.in_([PlanningJobStatus.QUEUED, PlanningJobStatus.RUNNING]),
            )
            .order_by(PlanningJob.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


def _is_stale(job: PlanningJob) -> bool:
    """A queued/running job whose row has not changed for longer than the
    worst-case model chain plus overhead. Its worker died (or the queue lost
    it), so it can never finish — report it as failed instead of letting the
    UI poll forever."""
    if job.status not in (PlanningJobStatus.QUEUED, PlanningJobStatus.RUNNING):
        return False
    updated = job.updated_at
    if updated is None:
        return False
    if updated.tzinfo is None:
        updated = updated.replace(tzinfo=timezone.utc)
    return (_now() - updated).total_seconds() > settings.planning_job_stale_seconds


async def _fail_if_stale(job: PlanningJob) -> None:
    if not _is_stale(job):
        return
    logger.warning(
        "planning_job_stale", job_id=job.id, project_id=job.project_id, status=job.status
    )
    job.status = PlanningJobStatus.FAILED
    job.error_code = "PLANNING_STALE"
    job.error_message = (
        "Planning stopped responding and was marked failed. Try again — no credits were used."
    )
    job.finished_at = _now()


async def start_planning_job(
    session: AsyncSession, *, user_id: str, project: Project, request: PlanRequest
) -> tuple[PlanningJob, bool]:
    """Record and enqueue a planning job. Returns (job, created).

    `created=False` means an identical request is already in flight and the
    caller should just poll it. This is the idempotency guarantee: two clicks,
    a double-submitted form, or a reload cannot start two Director calls and
    therefore cannot create two Productions for one intent.
    """
    try:
        status = ProjectStatus(project.status)
    except ValueError:
        # Legacy row with a status this enum never had: the same leniency
        # state_machine.assert_transition applies.
        status = None
    if status is not None and status not in PLANNABLE_STATUSES:
        raise InvalidGenerationParamsError(
            f"This project is '{project.status}' — planning is not available in that state",
            details={"status": project.status},
        )

    # Planning can move a FAILED/cancelled-back project into an active status, so
    # it takes the same owner-scoped serialization as creation and restore.
    from app.repository.projects import lock_owner_project_slot

    await lock_owner_project_slot(session, user_id)

    existing = await active_planning_job(session, project.id)
    if existing is not None:
        await _fail_if_stale(existing)
        await session.commit()
        if existing.status in (PlanningJobStatus.QUEUED, PlanningJobStatus.RUNNING):
            assert_same_planning_intent(existing.request_json, request)
            logger.info("planning_job_reused", job_id=existing.id, project_id=project.id)
            return existing, False

    job = PlanningJob(
        id="pjob_" + uuid4().hex,
        project_id=project.id,
        user_id=user_id,
        status=PlanningJobStatus.QUEUED,
        request_json=request.model_dump(mode="json"),
        attempts=0,
    )
    session.add(job)
    project.status = ProjectStatus.PLANNING
    project.error_message = None
    try:
        await session.commit()
    except IntegrityError:
        # Lost a race with a simultaneous submit: `uq_planning_job_active_project`
        # (migration 0016) only lets one queued/running row exist per project, so
        # the other request owns the Director call. Report that job instead of
        # returning a failed click.
        await session.rollback()
        competing = await active_planning_job(session, project.id)
        if competing is None:
            raise
        assert_same_planning_intent(competing.request_json, request)
        logger.info("planning_job_race_reused", job_id=competing.id, project_id=project.id)
        return competing, False

    from app.jobs.queue import enqueue_planning_job

    try:
        await enqueue_planning_job(job.id)
    except Exception as exc:  # noqa: BLE001 - surfaced as a real error, not a stuck job
        logger.error("planning_job_enqueue_failed", job_id=job.id, error=str(exc))
        job.status = PlanningJobStatus.FAILED
        job.error_code = "PLANNING_QUEUE_UNAVAILABLE"
        job.error_message = (
            "The planning queue is unavailable right now. Try again in a moment — no credits were used."
        )
        job.finished_at = _now()
        project.status = ProjectStatus.FAILED
        project.error_message = job.error_message
        await session.commit()
        raise PlanningJobError(job.error_message) from exc

    logger.info("planning_job_enqueued", job_id=job.id, project_id=project.id)
    return job, True


async def load_planning_job(
    session: AsyncSession, *, project_id: str, job_id: str
) -> PlanningJob | None:
    job = (
        await session.execute(
            select(PlanningJob).where(
                PlanningJob.id == job_id, PlanningJob.project_id == project_id
            )
        )
    ).scalar_one_or_none()
    if job is not None and _is_stale(job):
        await _fail_if_stale(job)
        await session.commit()
    return job


def planning_job_error(job: PlanningJob) -> dict[str, Any] | None:
    if not job.error_code:
        return None
    details = job.error_details or {}
    errors = details.get("errors")
    return {
        "code": job.error_code,
        "message": job.error_message or "Planning failed.",
        "errors": errors if isinstance(errors, list) else [],
    }


def planning_job_dict(job: PlanningJob) -> dict[str, Any]:
    """Wire shape shared by the start and status endpoints (and the project
    payload), so the polling UI has one parser."""
    return {
        "id": job.id,
        "project_id": job.project_id,
        "status": job.status,
        "attempts": job.attempts,
        "production_id": job.production_id,
        "error": planning_job_error(job),
        "created_at": job.created_at.isoformat() if job.created_at else None,
        "started_at": job.started_at.isoformat() if job.started_at else None,
        "finished_at": job.finished_at.isoformat() if job.finished_at else None,
        "elapsed_seconds": _seconds_since(job.started_at, job.finished_at),
        "queue_wait_seconds": (
            _seconds_since(job.created_at, job.started_at) if job.started_at else None
        ),
    }
