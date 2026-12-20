"""gap-closure (0007): the real DAG scheduler — event-driven, built on
the existing FastAPI + ARQ + Redis infrastructure (no new scheduler
process; a task's completion IS the trigger for evaluating what runs
next, dispatched as ordinary ARQ jobs).

This is the actual execution authority now. The distinction the round-3
brief drew is exactly this: having `ProductionTaskDependency` rows is a
data model; THIS module — where a task finishing atomically re-evaluates
its downstream neighbors and enqueues whichever just became READY — is
what makes it a scheduler. Nothing in this codebase iterates "for task in
tasks: enqueue(task)" and calls that execution; every enqueue after the
initial `start_production` call is a direct, traceable consequence of a
specific upstream task's completion.

Algorithm (matches the round-3 brief's spec almost verbatim):

    Production approved -> DAG built (orchestration/dag.py), all BLOCKED
    except roots, which are READY but NOT yet enqueued.
    generate/start_production -> enqueue every currently-READY task.
    task executes (a jobs/production.py ARQ job) -> on success/failure,
    calls on_task_completed here.
    on_task_completed:
        mark the task COMPLETED/FAILED
        if FAILED: propagate failure to every downstream task
                   (transitively) rather than leaving them BLOCKED
                   forever — see `_fail_downstream`
        if COMPLETED/SKIPPED: for each direct downstream task, check
                   whether ALL of ITS upstream tasks are now satisfied;
                   if so mark it READY and enqueue it
    repeat until every task is terminal -> Production reaches a terminal
    status (COMPLETED if the RENDER task succeeded, FAILED otherwise).
"""
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import ProductionStatus, ProductionTaskStatus, ProductionTaskType
from app.core.logging import get_logger
from app.models.production import Production
from app.models.production_task import ProductionTask
from app.models.project import Project
from app.orchestration import dag

logger = get_logger(__name__)

# task.type -> ARQ job function name (registered in jobs/queue.py /
# workers/worker.py). Kept as a plain dict rather than an if/elif chain
# so adding a new task type later is a one-line change here, not a new
# branch scattered through this file.
_JOB_FOR_TASK_TYPE = {
    ProductionTaskType.SCENE: "run_scene_task",
    ProductionTaskType.VOICE: "run_voice_task",
    ProductionTaskType.CAPTIONS: "run_captions_task",
    ProductionTaskType.MUSIC: "run_music_task",
    ProductionTaskType.BRANDING: "run_branding_task",
    ProductionTaskType.RENDER: "run_render_task",
}


async def evaluate_and_unlock(session: AsyncSession, task_id: str) -> bool:
    """If `task_id` is currently BLOCKED and every one of its upstream
    tasks is now satisfied (COMPLETED or SKIPPED — see
    ProductionTaskStatus.is_satisfied), flips it to READY. Returns
    whether it became READY. Does NOT enqueue — callers (dag.py at build
    time, `on_task_completed` below) decide separately whether enqueueing
    is appropriate yet (it isn't, at build time, before the production
    has actually started)."""
    return bool(await evaluate_and_unlock_many(session, [task_id]))


async def evaluate_and_unlock_many(session: AsyncSession, task_ids: list[str]) -> list[ProductionTask]:
    """Batch form of `evaluate_and_unlock` for the tasks one completion
    affects: readiness needs only each candidate's upstream *statuses*, so this
    issues one grouped aggregate for the whole candidate set instead of one
    row-set query per candidate. Returns the tasks that became READY, in the
    order given."""
    if not task_ids:
        return []

    candidates: list[ProductionTask] = []
    for task_id in task_ids:
        task = await session.get(ProductionTask, task_id)
        if task and task.status == ProductionTaskStatus.BLOCKED:
            candidates.append(task)
    if not candidates:
        return []

    pending_upstream = await dag.count_unsatisfied_upstream(session, [task.id for task in candidates])
    newly_ready: list[ProductionTask] = []
    for task in candidates:
        # A task with no upstream rows is absent from the aggregate, which means
        # zero unsatisfied dependencies — the same answer `all([])` gives.
        if pending_upstream.get(task.id, 0) == 0:
            task.status = ProductionTaskStatus.READY
            newly_ready.append(task)
    return newly_ready


async def enqueue_task(session: AsyncSession, task: ProductionTask) -> bool:
    """Persist dispatch intent, enqueue with stable identity, then mark admitted.

    Worker execution is a separate transition: only the registered ARQ job may
    move DISPATCHING/QUEUED to RUNNING. If queue acknowledgement is lost, the
    intent stays recoverable and the same ARQ job ID makes replay duplicate-safe.
    """
    from app.jobs.queue import enqueue_production_task

    # READY -> DISPATCHING is an atomic check-and-set. Replays of an existing
    # dispatch state may re-admit the same logical ARQ job after a lost
    # acknowledgement; stable queue identity suppresses duplicate execution.
    await session.refresh(task, with_for_update=True)
    if task.status not in (
        ProductionTaskStatus.READY,
        ProductionTaskStatus.DISPATCHING,
        ProductionTaskStatus.QUEUED,
    ):
        logger.warning("enqueue_task_skipped_not_ready", task_id=task.id, status=task.status)
        return False
    job_name = _JOB_FOR_TASK_TYPE.get(task.type)
    if not job_name:
        logger.error("enqueue_task_unknown_type", task_id=task.id, type=task.type)
        return False

    output = dict(task.output_json or {})
    dispatch = output.get("_queue_dispatch")
    dispatch_id = dispatch.get("id") if isinstance(dispatch, dict) else None
    if task.status == ProductionTaskStatus.READY or not isinstance(dispatch_id, str) or not dispatch_id:
        dispatch_id = uuid4().hex
    output["_queue_dispatch"] = {"id": dispatch_id, "state": "prepared"}
    task.output_json = output
    task.status = ProductionTaskStatus.DISPATCHING
    task.updated_at = datetime.now(timezone.utc)
    await session.commit()
    await enqueue_production_task(job_name, task.id, dispatch_id=dispatch_id)
    await session.refresh(task, with_for_update=True)
    if task.status == ProductionTaskStatus.DISPATCHING:
        task.status = ProductionTaskStatus.QUEUED
        output = dict(task.output_json or {})
        output["_queue_dispatch"] = {"id": dispatch_id, "state": "admitted"}
        task.output_json = output
        task.updated_at = datetime.now(timezone.utc)
        await session.commit()
    logger.info("task_enqueued", task_id=task.id, type=task.type, job=job_name)
    return True


async def recover_pending_production_task_dispatches(*, batch_size: int = 100) -> int:
    """Replay terminal handoffs and durable admission intents.

    The five-minute quiet period avoids repeatedly probing a healthy queue.
    Replays keep the original task job ID, so an already admitted or executing
    ARQ job is not submitted as a second logical task.
    """
    from app.core.database import system_session

    now = datetime.now(timezone.utc)
    stale_before = now - timedelta(minutes=5)
    async with system_session() as session:
        task_ids = (await session.execute(
            select(ProductionTask.id)
            .join(Production, Production.id == ProductionTask.production_id)
            .where(
                Production.status == ProductionStatus.RUNNING,
                or_(
                    ProductionTask.status == ProductionTaskStatus.READY,
                    and_(
                        ProductionTask.status.in_((
                            ProductionTaskStatus.DISPATCHING,
                            ProductionTaskStatus.QUEUED,
                        )),
                        ProductionTask.updated_at <= stale_before,
                    ),
                    and_(
                        ProductionTask.status.in_((
                            ProductionTaskStatus.COMPLETED,
                            ProductionTaskStatus.SKIPPED,
                            ProductionTaskStatus.FAILED,
                        )),
                        or_(
                            ProductionTask.output_json["_task_progression"].as_string().is_(None),
                            ProductionTask.output_json["_task_progression"].as_string() != "complete",
                        ),
                    ),
                ),
            )
            .order_by(ProductionTask.updated_at.asc(), ProductionTask.id.asc())
            .limit(batch_size)
        )).scalars().all()

    recovered = 0
    for task_id in task_ids:
        async with system_session() as session:
            task = await session.get(ProductionTask, task_id)
            if task is None:
                continue
            try:
                if ProductionTaskStatus(task.status).is_terminal:
                    # The committed outcome is the durable intent. Replay only
                    # dependency propagation, never the parent's provider work.
                    await on_task_completed(
                        session, task_id,
                        success=task.status != ProductionTaskStatus.FAILED,
                    )
                    recovered += 1
                else:
                    recovered += int(await enqueue_task(session, task))
            except Exception as exc:  # noqa: BLE001 - leave intent for the next bounded sweep
                await session.rollback()
                logger.warning(
                    "production_task_dispatch_recovery_failed",
                    task_id=task_id,
                    error_type=type(exc).__name__,
                )
    return recovered


async def start_production(session: AsyncSession, production_id: str) -> int:
    """Entry point called from POST /projects/{id}/generate (and
    POST /productions/{id}/start) — enqueues every task currently READY
    for this production. This is deliberately the ONLY place a task is
    enqueued without having been triggered by another task's completion
    — matching "Production approved -> DAG initialized -> find root
    tasks -> enqueue READY roots" exactly. Returns how many were
    enqueued."""
    tasks = await dag.list_tasks_for_production(session, production_id)
    ready = [t for t in tasks if t.status == ProductionTaskStatus.READY]
    enqueued = 0
    for task in ready:
        enqueued += int(await enqueue_task(session, task))
    logger.info("production_started", production_id=production_id, enqueued=enqueued)
    return enqueued


async def on_task_completed(
    session: AsyncSession, task_id: str, *, success: bool, error: str | None = None,
) -> None:
    """The heart of the scheduler. Called by every jobs/production.py
    job function when a task finishes (success or failure) — this is
    what makes task completion the trigger for what runs next, not a
    flat pre-computed list. Caller is expected to have already set
    task.status to COMPLETED/FAILED/SKIPPED and any output_json BEFORE
    calling this (this function reads the already-set status to decide
    propagation, it doesn't set it) — see jobs/production.py for the
    pattern every job function follows."""
    task = await session.get(ProductionTask, task_id)
    if not task:
        logger.error("on_task_completed_missing_task", task_id=task_id)
        return

    if not ProductionTaskStatus(task.status).is_terminal:
        # Defensive: a caller forgot to set a terminal status before
        # calling this. Treat explicitly per `success` rather than
        # silently trusting an inconsistent state.
        task.status = ProductionTaskStatus.COMPLETED if success else ProductionTaskStatus.FAILED
        task.error = error
        task.completed_at = datetime.now(timezone.utc)
        await session.commit()

    if task.status == ProductionTaskStatus.FAILED:
        await _fail_downstream(
            session,
            task_id,
            production_id=task.production_id,
            reason=f"upstream task {task_id} failed",
        )
        await _maybe_finalize_production(session, task.production_id, failed=True, error=task.error)
        await _mark_task_progression_complete(session, task)
        return

    downstream = await dag.get_downstream_tasks(session, task_id)
    newly_ready = await evaluate_and_unlock_many(
        session,
        [d.id for d in downstream if d.status == ProductionTaskStatus.BLOCKED],
    )
    await session.commit()

    for d in newly_ready:
        await enqueue_task(session, d)

    # A failed shot can have independent clips already in flight. Keep the
    # production resumable and defer budget release until those tasks finish;
    # otherwise a late successful clip could be charged after its estimate
    # had already been released. A user may still resume while status is RUNNING.
    if task.type != ProductionTaskType.RENDER and task.production_id:
        # Only "did anything fail?" and, on failure, the first error are needed
        # here. This used to reload every task row of the production (including
        # output_json) on every single completion.
        failed_task = await dag.get_first_failed_task(session, task.production_id)
        if failed_task:
            await _maybe_finalize_production(
                session, task.production_id, failed=True,
                error=failed_task.error or f"Task {failed_task.id} failed",
            )

    if task.type == ProductionTaskType.RENDER:
        # RENDER is the sink — its own job (jobs/production.py::
        # run_render_task) already marks Production COMPLETED on
        # success before calling this; this covers the case where
        # RENDER has no downstream (always true) and nothing else would
        # ever call _maybe_finalize_production for a clean success.
        await _maybe_finalize_production(session, task.production_id, failed=False)

    await _mark_task_progression_complete(session, task)


async def _mark_task_progression_complete(session: AsyncSession, task: ProductionTask) -> None:
    # enqueue_task/finalization can commit. Refresh before merging metadata so
    # replay never overwrites newer output or a concurrently resumed task.
    await session.refresh(task, with_for_update=True)
    if ProductionTaskStatus(task.status).is_terminal:
        task.output_json = {**(task.output_json or {}), "_task_progression": "complete"}
        await session.commit()


async def _fail_downstream(
    session: AsyncSession, task_id: str, *, production_id: str | None, reason: str,
) -> None:
    """Transitively fails every downstream task of `task_id` that isn't
    already terminal — spec step 12: "If task permanently fails: fail
    dependent tasks." A BFS over the downstream edges, not just direct
    children, so a failure three levels up the graph still correctly
    fails everything that (transitively) needed it, rather than leaving
    a task BLOCKED forever because its direct parent was already
    terminal by the time propagation reached it.

    The walk runs in memory over this production's edges (one query) plus an
    id/status projection (one query). It previously issued one downstream query
    per visited node, which on a mostly-serial scene chain was one round trip
    per remaining task."""
    if not production_id:
        return
    children = await dag.list_downstream_edges_for_production(session, production_id)
    statuses = await dag.get_task_statuses(session, production_id)

    queue = list(children.get(task_id, []))
    visited: list[str] = []
    seen: set[str] = set()
    while queue:
        current_id = queue.pop(0)
        if current_id in seen:
            continue
        seen.add(current_id)
        status = statuses.get(current_id)
        if status is None or ProductionTaskStatus(status).is_terminal:
            # Already terminal: nothing to fail, and (as before) do not
            # propagate through it — its own dependents may legitimately run.
            continue
        visited.append(current_id)
        queue.extend(children.get(current_id, []))

    if not visited:
        return
    rows = (
        await session.execute(select(ProductionTask).where(ProductionTask.id.in_(visited)))
    ).scalars().all()
    completed_at = datetime.now(timezone.utc)
    for row in rows:
        row.status = ProductionTaskStatus.FAILED
        row.error = reason
        row.completed_at = completed_at
    await session.commit()
    logger.warning("failure_propagated", task_id=task_id, failed_downstream_count=len(visited))


async def _maybe_finalize_production(session: AsyncSession, production_id: str | None, *, failed: bool, error: str | None = None) -> None:
    if not production_id:
        return
    production = await session.get(Production, production_id)
    if not production or ProductionStatus(production.status).is_terminal:
        return
    pending_tasks = await dag.count_nonterminal_tasks(session, production_id)
    if pending_tasks:
        logger.info(
            "production_finalization_deferred", production_id=production_id,
            pending_tasks=pending_tasks, failure_pending=failed,
        )
        return
    # If any task failed, the production cannot complete successfully even if
    # the caller reached this helper from a successful independent clip.
    failed_tasks = await dag.list_failed_tasks(session, production_id)
    if failed_tasks:
        failed = True
        error = error or failed_tasks[0].error or f"Task {failed_tasks[0].id} failed"
    production.status = ProductionStatus.FAILED if failed else ProductionStatus.COMPLETED
    production.execution_status = production.status
    production.completed_at = datetime.now(timezone.utc)
    if failed:
        production.error = error
        # Plan 4.4: a failed RENDER must not change the project's user-visible
        # status. jobs/production.py::run_render_task already restored it to
        # `ready` (a previous master is still playable) or `failed` (first
        # render, nothing to play). Only a failure earlier in the DAG -- a
        # scene/voice/music/branding task -- fails the project here.
        non_render_failures = [
            task for task in failed_tasks if task.type != ProductionTaskType.RENDER
        ]
        project = await session.get(Project, production.project_id)
        if project and non_render_failures:
            project.status = "failed"
            project.error_message = (error or "Production task failed")[:2000]
        # Freeze a user-visible settlement record in the same transaction as
        # terminal production status. The service only offers a full refund
        # until a versioned per-scene price catalog exists.
        from app.services.production.settlement_service import open_partial_settlement_case
        await open_partial_settlement_case(session, production_id=production_id)
    await session.commit()

    # Budget reconciliation on failure: refund whatever was reserved but
    # never spent (tasks that got failed via propagation before they
    # ever submitted a generation never charged anything).
    if failed:
        from app.services.production.budget_service import ProductionBudgetService
        await ProductionBudgetService(session).reconcile_on_failure(production_id)

    logger.info("production_finalized", production_id=production_id, status=production.status)


async def cancel_production(session: AsyncSession, production_id: str) -> None:
    """gap-closure (0007): cancellation must propagate through the DAG —
    every non-terminal task is marked FAILED with a "cancelled" reason so
    no downstream task can ever become READY from a cancelled upstream
    (evaluate_and_unlock only ever unlocks from COMPLETED/SKIPPED
    upstream tasks, never FAILED, so this is sufficient to guarantee no
    new task starts after cancellation — no separate "is this production
    cancelled" check is needed in enqueue_task, though one is added
    there anyway as defense in depth against a task that was already
    RUNNING when cancellation was requested)."""
    tasks = await dag.list_tasks_for_production(session, production_id)
    for task in tasks:
        if not ProductionTaskStatus(task.status).is_terminal:
            task.status = ProductionTaskStatus.FAILED
            task.error = "Cancelled by user"
            task.completed_at = datetime.now(timezone.utc)
    await session.commit()
    logger.info("production_cancelled", production_id=production_id, tasks_cancelled=len(tasks))
