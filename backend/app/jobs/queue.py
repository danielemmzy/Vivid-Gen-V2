"""Enqueue helper shared by the webhook handler and the movie service.
Kept separate from workers/worker.py so the API process (which enqueues)
doesn't need to import worker startup config."""
import asyncio
from collections import OrderedDict
from time import time

from arq import create_pool
from arq.connections import RedisSettings

from app.core.config import settings
from app.monitoring.metrics import (
    queue_enqueue_attempt_total,
    queue_enqueue_duplicate_total,
)

_pool = None
_pool_lock: asyncio.Lock | None = None

# T11A instrumentation. Duplicate-enqueue rate is
# `vivid_queue_enqueue_duplicate_total / vivid_queue_enqueue_attempt_total`:
# a repeat is the same (job, entity) handed off again inside this window.
# Every attempt is still enqueued — this is observational only, so retry and
# recovery semantics are unchanged.
_DUPLICATE_WINDOW_SECONDS = 60
_MAX_TRACKED_ENQUEUES = 4096
_recent_enqueues: "OrderedDict[tuple[str, str], float]" = OrderedDict()


def _get_pool_lock() -> asyncio.Lock:
    global _pool_lock
    if _pool_lock is None:
        _pool_lock = asyncio.Lock()
    return _pool_lock


async def get_queue():
    global _pool
    if _pool is None:
        # Two concurrent first callers (a request and a webhook, say) used to
        # build two Redis pools and leak one. Double-checked under a lock.
        async with _get_pool_lock():
            if _pool is None:
                _pool = await create_pool(RedisSettings.from_dsn(settings.redis_url))
    return _pool


def _prune(now: float) -> None:
    cutoff = now - _DUPLICATE_WINDOW_SECONDS
    while _recent_enqueues:
        key, seen_at = next(iter(_recent_enqueues.items()))
        if seen_at >= cutoff and len(_recent_enqueues) < _MAX_TRACKED_ENQUEUES:
            break
        _recent_enqueues.popitem(last=False)


def _track_enqueue(job_name: str, entity_id: str) -> None:
    now = time()
    _prune(now)
    key = (job_name, entity_id)
    queue_enqueue_attempt_total.labels(job=job_name).inc()
    if key in _recent_enqueues:
        queue_enqueue_duplicate_total.labels(job=job_name).inc()
        _recent_enqueues.move_to_end(key)
    _recent_enqueues[key] = now
    _prune(now)


async def _enqueue(
    pool,
    job_name: str,
    entity_id: str,
    *,
    expires: int,
    job_id: str | None = None,
):
    _track_enqueue(job_name, entity_id)
    kwargs: dict = {"_expires": expires}
    if job_id is not None:
        kwargs["_job_id"] = job_id
    return await pool.enqueue_job(job_name, entity_id, **kwargs)


async def enqueue_generation_submission(generation_id: str) -> None:
    """Durably hand a reserved generation to the worker pool."""
    pool = await get_queue()
    await _enqueue(
        pool, "submit_generation", generation_id, expires=3600,
        job_id=f"generation-submission:{generation_id}",
    )


async def enqueue_generation_finalize(generation_id: str) -> None:
    pool = await get_queue()
    await _enqueue(
        pool,
        "finalize_generation",
        generation_id,
        expires=3600,
        job_id=f"generation-finalize:{generation_id}",
    )


async def enqueue_provider_cancellation(generation_id: str) -> None:
    """Request provider cancellation with one stable ARQ identity per job."""
    pool = await get_queue()
    await _enqueue(
        pool,
        "cancel_generation_provider",
        generation_id,
        expires=3600,
        job_id=f"cancel-generation:{generation_id}",
    )


async def enqueue_production_task(job_name: str, task_id: str, *, dispatch_id: str) -> None:
    """gap-closure (0007): the DAG scheduler's actual dispatch mechanism
    — orchestration/scheduler.py::enqueue_task calls this with whichever
    of the six jobs/production.py job names matches the task's type.
    Replaces `enqueue_movie_assembly` (the old flat "assemble everything"
    trigger, removed this round along with jobs/media.py)."""
    pool = await get_queue()
    await _enqueue(
        pool,
        job_name,
        task_id,
        expires=settings.movie_assembly_max_seconds,
        job_id=f"production-task:{task_id}:{dispatch_id}",
    )


async def enqueue_preview_render(render_job_id: str, *, attempt: int = 1) -> None:
    """Hand a preview RenderJob to the worker pool (jobs/preview.py).

    Each attempt has a deterministic queue identity. The approved single
    transient retry reuses the same RenderJob and changes only the attempt ID.
    """
    pool = await get_queue()
    await _enqueue(
        pool,
        "run_preview_render",
        render_job_id,
        expires=settings.movie_assembly_max_seconds,
        job_id=f"preview:{render_job_id}" if attempt == 1 else f"preview:{render_job_id}:attempt:{attempt}",
    )


async def enqueue_planning_job(job_id: str) -> None:
    """Hand a durable planning job to the worker pool.

    `_job_id` is derived from the row id, so enqueueing the same job twice is
    a no-op in ARQ rather than a second Director call.
    """
    pool = await get_queue()
    await _enqueue(
        pool,
        "run_planning_job",
        job_id,
        expires=settings.planning_job_stale_seconds,
        job_id=f"planning:{job_id}",
    )
