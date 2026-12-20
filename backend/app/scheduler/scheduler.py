"""Lightweight in-process scheduler using asyncio, wired into the FastAPI
app lifespan (see main.py). For a single-instance deploy this is enough;
if the API ever runs as multiple replicas, move this loop into its own
one-replica process (or use a distributed scheduler / Redis lock) so the
sweep doesn't run N times concurrently."""
import asyncio

from app.core.config import settings
from app.core.logging import get_logger
from app.jobs.cleanup import (
    process_due_production_settlements,
    purge_expired_temporary_uploads,
    purge_expired_trashed_files,
    recover_interrupted_render_jobs,
    purge_old_previews,
    purge_old_webhook_events,
)
from app.jobs.storage_inventory import reconcile_stored_file_sizes
from app.orchestration.scheduler import recover_pending_production_task_dispatches
from app.scheduler.tasks import replay_pending_fal_callbacks, sweep_stuck_generations

logger = get_logger(__name__)


async def _wait_for_next_iteration(
    stop_event: asyncio.Event,
    leadership_lost: asyncio.Event | None,
    timeout: float,
) -> None:
    """Sleep until the interval elapses, or until either event is set.

    Both events are awaited so a shutdown stays prompt and a lost lock is
    noticed without waiting for the full reconciliation interval. No Redis
    request is made here; the renewal task owns lock liveness.
    """
    waiters = [asyncio.create_task(stop_event.wait())]
    if leadership_lost is not None:
        waiters.append(asyncio.create_task(leadership_lost.wait()))
    try:
        await asyncio.wait(waiters, timeout=timeout, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for waiter in waiters:
            waiter.cancel()
        await asyncio.gather(*waiters, return_exceptions=True)


async def run_scheduler_loop(
    stop_event: asyncio.Event,
    leadership_lost: asyncio.Event | None = None,
) -> None:
    cleanup_counter = 0
    while not stop_event.is_set():
        if leadership_lost is not None and leadership_lost.is_set():
            logger.warning("scheduler_sweep_stopped", reason="leadership_lost")
            return
        try:
            try:
                task_dispatches = await recover_pending_production_task_dispatches()
                if task_dispatches:
                    logger.info("production_task_dispatches_recovered", count=task_dispatches)
            except Exception as exc:  # noqa: BLE001 - recovery must not starve unrelated schedulers
                logger.error("production_task_dispatch_recovery_failed", error_type=type(exc).__name__)
            await sweep_stuck_generations()
            callbacks = await replay_pending_fal_callbacks()
            if callbacks:
                logger.info("pending_fal_callbacks_recovered", count=callbacks)
            settlements = await process_due_production_settlements()
            if settlements:
                logger.info("production_settlements_processed", count=settlements)
            cleanup_counter += 1
            if cleanup_counter % 12 == 0:  # roughly once an hour at the default 5-minute interval
                purged = await purge_old_webhook_events()
                if purged:
                    logger.info("webhook_events_purged", count=purged)
                previews = await purge_old_previews()
                if previews:
                    logger.info("previews_purged", count=previews)
                uploads = await purge_expired_temporary_uploads()
                if uploads:
                    logger.info("temporary_uploads_purged", count=uploads)
                trashed = await purge_expired_trashed_files()
                if trashed:
                    logger.info("stored_files_purged", count=trashed)
                interrupted = await recover_interrupted_render_jobs()
                if interrupted:
                    logger.info("render_jobs_recovered", count=interrupted)
                inventory = await reconcile_stored_file_sizes()
                if inventory:
                    logger.info("stored_file_sizes_reconciled", checked=inventory)
        except Exception as exc:  # noqa: BLE001 - the scheduler loop must never die
            logger.error("scheduler_iteration_failed", error=str(exc))
        await _wait_for_next_iteration(
            stop_event, leadership_lost, settings.reconciliation_interval_seconds
        )
