"""The background AI Director job.

Why this exists: `POST /projects/{id}/plan` blocked the storyboard screen for
the whole model call. The work is unchanged — same prompt, same tool schema,
same free-model fallback chain, same `plan_validator` gate — it just runs in
the existing ARQ worker so the HTTP request returns immediately.

Failure policy (deliberately different from a plain ARQ job): a *model*
failure is a normal outcome here, not a worker fault. The Director chain has
already tried every configured model, so re-running the job would just wait
again for a repeat failure. This job therefore records the failure on the
`planning_job` row and returns normally. ARQ only re-runs it when the worker
itself died mid-run (the job never returned), which is the one case where a
retry is actually different.
"""
from datetime import datetime, timezone

from pydantic import ValidationError

from app.core.config import settings
from app.core.constants import PlanningJobStatus, ProjectStatus
from app.core.database import system_session
from app.core.exceptions import VividGenError
from app.core.logging import get_logger
from app.models.planning_job import PlanningJob
from app.models.project import Project
from app.services.planning import PlanRequest, run_plan

logger = get_logger(__name__)


def _now() -> datetime:
    return datetime.now(timezone.utc)


async def run_planning_job(ctx, job_id: str) -> None:
    """ARQ entry point. The session boundary lives here; the lifecycle lives
    in `_run_planning_job` so it can be exercised directly in tests."""
    async with system_session() as session:
        await _run_planning_job(session, job_id)


async def _run_planning_job(session, job_id: str) -> None:
    job = await session.get(PlanningJob, job_id)
    if job is None:
        # Expired/cleaned-up record: nothing to report and nobody polling.
        logger.error("planning_job_missing", job_id=job_id)
        return
    if job.status == PlanningJobStatus.SUCCEEDED:
        # Replay after a worker restart that lost the result ack: the
        # production already exists, so re-planning would duplicate it.
        logger.info("planning_job_already_succeeded", job_id=job_id)
        return
    if job.attempts >= settings.planning_job_max_attempts:
        job.status = PlanningJobStatus.FAILED
        job.error_code = "PLANNING_RETRY_EXHAUSTED"
        job.error_message = (
            "Planning kept stopping before it finished. Try again — no credits were used."
        )
        job.finished_at = _now()
        await session.commit()
        logger.error("planning_job_attempts_exhausted", job_id=job_id, attempts=job.attempts)
        return

    job.attempts += 1
    job.status = PlanningJobStatus.RUNNING
    job.started_at = job.started_at or _now()
    job.finished_at = None
    job.error_code = None
    job.error_message = None
    job.error_details = None
    await session.commit()

    project = await session.get(Project, job.project_id)
    if project is None:
        job.status = PlanningJobStatus.FAILED
        job.error_code = "PROJECT_MISSING"
        job.error_message = "This project no longer exists."
        job.finished_at = _now()
        await session.commit()
        logger.error("planning_job_project_missing", job_id=job_id)
        return

    try:
        request = PlanRequest.model_validate(job.request_json or {})
    except ValidationError as exc:
        job.status = PlanningJobStatus.FAILED
        job.error_code = "INVALID_PLAN_REQUEST"
        job.error_message = "This planning request is no longer valid. Start a new storyboard."
        job.finished_at = _now()
        await session.commit()
        logger.error("planning_job_request_invalid", job_id=job_id, error=str(exc)[:400])
        return

    if project.status in (
        ProjectStatus.CANCELLED,
        ProjectStatus.GENERATING,
        ProjectStatus.ASSEMBLING,
        ProjectStatus.READY,
    ):
        job.status = PlanningJobStatus.FAILED
        job.error_code = "PROJECT_NOT_PLANNABLE"
        job.error_message = (
            f"This project is '{project.status}', so planning was stopped. "
            "Nothing was created and no credits were used."
        )
        job.finished_at = _now()
        await session.commit()
        logger.warning("planning_job_project_state", job_id=job_id, status=project.status)
        return

    try:
        production = await run_plan(
            session, user_id=job.user_id, project=project, request=request
        )
    except VividGenError as exc:
        job.status = PlanningJobStatus.FAILED
        job.error_code = exc.code
        job.error_message = exc.message
        job.error_details = exc.details or None
        job.finished_at = _now()
        # Only roll the project back if planning did not already finish.
        # `run_plan` commits the Production before returning, so a later
        # failure must not overwrite a valid awaiting_approval project.
        if project.status == ProjectStatus.PLANNING:
            project.status = ProjectStatus.FAILED
            project.error_message = exc.message
        await session.commit()
        logger.warning("planning_job_failed", job_id=job_id, code=exc.code, error=exc.message)
        return
    except Exception as exc:  # noqa: BLE001 - a job must record its own death
        job.status = PlanningJobStatus.FAILED
        job.error_code = "PLANNING_FAILED"
        job.error_message = (
            "The AI Director could not finish this storyboard. Try again — no credits were used."
        )
        job.finished_at = _now()
        if project.status == ProjectStatus.PLANNING:
            project.status = ProjectStatus.FAILED
            project.error_message = job.error_message
        await session.commit()
        logger.exception("planning_job_crashed", job_id=job_id, error=str(exc)[:400])
        return

    job.status = PlanningJobStatus.SUCCEEDED
    job.production_id = production.id
    job.finished_at = _now()
    await session.commit()
    logger.info(
        "planning_job_succeeded",
        job_id=job_id,
        project_id=job.project_id,
        production_id=production.id,
        attempts=job.attempts,
    )
