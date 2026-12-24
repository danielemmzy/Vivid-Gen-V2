"""T11A-D: enqueue volume and duplicate-attempt rate, measured with fakes.

The queue already counts two events (`app/jobs/queue.py`):

* `vivid_queue_enqueue_attempt_total{job}` -- increments once per hand-off
  attempt, before the ARQ call, whether or not ARQ accepts it;
* `vivid_queue_enqueue_duplicate_total{job}` -- increments when the same
  `(job_name, entity_id)` pair is attempted again inside
  `_DUPLICATE_WINDOW_SECONDS` (60 s).

So for a measurement window:

    attempts   (denominator) = sum of attempt deltas across jobs
    duplicates (numerator)   = sum of duplicate deltas across jobs
    duplicate-attempt rate   = duplicates / attempts   (undefined at 0 attempts)

A "duplicate attempt" is a repeated hand-off *attempt*, not necessarily a
second job: ARQ suppresses a repeat only when the caller supplies a derived
`_job_id` (preview renders, planning jobs). Generation and production-task
hand-offs have no `_job_id`, so a repeated attempt really does create a second
queued job. Both counts are asserted separately here.

Every scenario replaces the ARQ pool, the repository, the credit service and
`system_session`; nothing connects to PostgreSQL, Redis, ARQ or a provider.
The sweep is the real `sweep_stuck_generations`; the queue helpers are the real
ones, so the committed instrumentation does the counting.

Working-tree note: the attempt/duplicate tracking is committed at HEAD. The
`enqueue_preview_render` / `enqueue_planning_job` helpers exercised by the
`_job_id` scenario are uncommitted working-tree additions.
"""
from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.core.config import settings
from app.jobs import queue
from app.monitoring.metrics import (
    queue_enqueue_attempt_total,
    queue_enqueue_duplicate_total,
)
from app.scheduler import tasks

JOBS = (
    "submit_generation",
    "finalize_generation",
    "run_preview_render",
    "run_planning_job",
    "run_voice_task",
)

# `GenerationRepository.list_stuck` clamps one sweep to this many rows.
STUCK_SCAN_LIMIT = 200


def _value(metric, job: str) -> float:
    return metric.labels(job=job)._value.get()


class Measurement:
    """Delta of the two queue counters across one scenario."""

    def __init__(self) -> None:
        self.before = {
            job: (_value(queue_enqueue_attempt_total, job), _value(queue_enqueue_duplicate_total, job))
            for job in JOBS
        }

    def per_job(self) -> dict[str, dict[str, float]]:
        result: dict[str, dict[str, float]] = {}
        for job, (attempts_before, duplicates_before) in self.before.items():
            attempts = _value(queue_enqueue_attempt_total, job) - attempts_before
            duplicates = _value(queue_enqueue_duplicate_total, job) - duplicates_before
            result[job] = {"attempts": attempts, "duplicates": duplicates}
        return result

    def attempts(self) -> float:
        return sum(entry["attempts"] for entry in self.per_job().values())

    def duplicates(self) -> float:
        return sum(entry["duplicates"] for entry in self.per_job().values())

    def rate(self) -> float | None:
        attempts = self.attempts()
        return self.duplicates() / attempts if attempts else None


class FakeArqPool:
    """ARQ's observable contract: a known `_job_id` makes a repeat a no-op."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict]] = []
        self.created: list[tuple[str, str, dict]] = []
        self.suppressed: list[tuple[str, str, dict]] = []
        self._seen_job_ids: dict[str, tuple[str, str, dict]] = {}

    async def enqueue_job(self, job_name, entity_id, **kwargs):
        call = (job_name, entity_id, dict(kwargs))
        self.calls.append(call)
        job_id = kwargs.get("_job_id")
        if job_id is not None:
            if job_id in self._seen_job_ids:
                self.suppressed.append(call)
                return None
            self._seen_job_ids[job_id] = call
        self.created.append(call)
        return object()


@pytest.fixture
def bench(monkeypatch):
    """Fake ARQ pool plus a frozen duplicate-window clock."""
    pool = FakeArqPool()

    async def fake_get_queue():
        return pool

    monkeypatch.setattr(queue, "get_queue", fake_get_queue)
    monkeypatch.setattr(queue, "_recent_enqueues", type(queue._recent_enqueues)())
    state = SimpleNamespace(pool=pool, clock={"now": 1000.0})
    monkeypatch.setattr(queue, "time", lambda: state.clock["now"])
    return state


class _CheckpointResult:
    def __init__(self, value) -> None:
        self._value = value

    def scalar_one_or_none(self):
        return self._value


def _checkpoint_key(statement):
    """The checkpoint key a seed-or-lock statement is about."""
    try:
        params = statement.compile().params
    except Exception:  # noqa: BLE001 - the fake only needs the key
        return None
    for value in params.values():
        if isinstance(value, str) and value.endswith("scan:v1"):
            return value
    return None


class _Session:
    def __init__(self, harness) -> None:
        self._harness = harness

    async def get(self, model, key, **kwargs):
        del kwargs
        if model.__name__ != "SchedulerCheckpoint":
            return None
        return self._harness.checkpoints.get(key)

    async def execute(self, statement, *args, **kwargs):
        """The sweep seeds its singleton checkpoint with insert-or-ignore."""
        from app.models.scheduler_checkpoint import SchedulerCheckpoint

        key = _checkpoint_key(statement)
        if key is None:
            return _CheckpointResult(None)
        self._harness.checkpoints.setdefault(key, SchedulerCheckpoint(checkpoint_key=key))
        return _CheckpointResult(self._harness.checkpoints[key])

    def add(self, checkpoint) -> None:
        self._harness.checkpoints[checkpoint.checkpoint_key] = checkpoint

    async def commit(self) -> None:
        self._harness.commits += 1


class SweepHarness:
    def __init__(self, rows) -> None:
        self.rows = rows
        self.refunds: list[tuple[str, str, int, str]] = []
        self.commits = 0
        self.checkpoints = {}


def _row(status, *, provider_request_id=None, credits=5):
    return SimpleNamespace(
        id=f"gen_{uuid4().hex[:20]}",
        created_at=datetime(2000, 1, 1, tzinfo=UTC),
        user_id=f"user_{uuid4().hex[:12]}",
        status=status,
        provider_request_id=provider_request_id,
        metadata_json=None,
        credits_reserved=credits,
        error_code=None,
        failed_at=None,
    )


def _install_sweep(monkeypatch, harness: SweepHarness) -> None:
    class FakeRepository:
        def __init__(self, session) -> None:
            self.session = session

        async def list_stuck(self, cutoff, cursor=None):
            return list(harness.rows)

        async def get_for_update(self, generation_id):
            return next((row for row in harness.rows if row.id == generation_id), None)

    @asynccontextmanager
    async def fake_system_session():
        yield _Session(harness)

    def no_provider(*args, **kwargs):
        raise AssertionError("the volume benchmark must not poll a provider")

    async def no_progressions():
        return 0

    monkeypatch.setattr(tasks, "system_session", fake_system_session)
    monkeypatch.setattr(tasks, "enqueue_generation_finalize", queue.enqueue_generation_finalize)
    monkeypatch.setattr(tasks, "enqueue_generation_submission", queue.enqueue_generation_submission)
    monkeypatch.setattr(tasks, "recover_completed_generation_progressions", no_progressions)
    monkeypatch.setattr(tasks, "GenerationRepository", FakeRepository)

    monkeypatch.setattr(tasks, "fal_client", SimpleNamespace(status=no_provider))
    monkeypatch.setattr(
        tasks,
        "settings",
        SimpleNamespace(generation_provider="fake", stuck_generation_minutes=30),
    )


async def _sweeps(monkeypatch, bench, rows, *, sweeps: int, gap_seconds: float = 0.0):
    """Run the real sweep `sweeps` times, optionally advancing the fake clock."""
    _install_sweep(monkeypatch, SweepHarness(rows))
    for index in range(sweeps):
        if index:
            bench.clock["now"] += gap_seconds
        await tasks.sweep_stuck_generations()


def _report(name: str, measurement: Measurement, pool: FakeArqPool) -> None:
    rate = measurement.rate()
    rendered = "n/a (0 attempts)" if rate is None else f"{rate:.1%}"
    print(
        f"\n{name}\n"
        f"  attempts={measurement.attempts():.0f} "
        f"duplicates={measurement.duplicates():.0f} "
        f"rate={rendered} "
        f"jobs_created={len(pool.created)} jobs_suppressed={len(pool.suppressed)}"
    )


async def test_production_cadence_has_no_duplicate_attempts(monkeypatch, bench):
    """Default sweeps are 300 s apart, longer than the 60 s duplicate window."""
    assert settings.reconciliation_interval_seconds > queue._DUPLICATE_WINDOW_SECONDS

    rows = [_row("postprocessing") for _ in range(25)]
    measurement = Measurement()

    await _sweeps(
        monkeypatch,
        bench,
        rows,
        sweeps=3,
        gap_seconds=settings.reconciliation_interval_seconds,
    )

    assert measurement.attempts() == 75
    assert measurement.duplicates() == 0
    assert measurement.rate() == 0.0
    # Stable job IDs suppress already-enqueued finalize hand-offs across sweeps.
    assert len(bench.pool.created) == 25
    assert len(bench.pool.suppressed) == 50
    _report("project cadence: 25 stuck rows x 3 sweeps, 300 s apart", measurement, bench.pool)


async def test_burst_sweeps_duplicate_every_repeat_after_the_first(monkeypatch, bench):
    rows = [_row("postprocessing") for _ in range(25)]
    measurement = Measurement()

    await _sweeps(monkeypatch, bench, rows, sweeps=4, gap_seconds=5)

    assert measurement.attempts() == 100
    assert measurement.duplicates() == 75
    assert measurement.rate() == pytest.approx(0.75)
    assert len(bench.pool.created) == 25
    assert len(bench.pool.suppressed) == 75
    _report("burst: 25 stuck rows x 4 sweeps, 5 s apart", measurement, bench.pool)


async def test_a_leadership_reacquisition_duplicates_the_second_sweep(monkeypatch, bench):
    """The same process loses and regains the lock, then sweeps the same rows.

    `_recent_enqueues` lives in process memory, so this is the hand-off shape
    the counter can actually see: the same scheduler process sweeping twice
    back-to-back inside the 60 s window.
    """
    rows = [_row("queued") for _ in range(10)]
    measurement = Measurement()

    await _sweeps(monkeypatch, bench, rows, sweeps=2, gap_seconds=0)

    assert measurement.attempts() == 20
    assert measurement.duplicates() == 10
    assert measurement.rate() == pytest.approx(0.5)
    assert measurement.per_job()["submit_generation"] == {
        "attempts": 20,
        "duplicates": 10,
    }
    _report("leadership reacquisition: 10 rows, same process sweeps twice", measurement, bench.pool)


async def test_a_cross_process_handoff_is_invisible_to_the_counter(monkeypatch, bench):
    """Measurement boundary: a different replica has its own `_recent_enqueues`.

    The scheduler is a standalone process (`python -m app.scheduler.run`), so a
    lock hand-off to another replica re-enqueues the same rows with a fresh
    tracker. The duplicate counter cannot see that, which makes the reported
    rate an intra-process lower bound. Simulated by clearing the tracker between
    the two sweeps.
    """
    rows = [_row("postprocessing") for _ in range(10)]
    measurement = Measurement()

    await _sweeps(monkeypatch, bench, rows, sweeps=1)
    # A second replica starts with empty process-local state.
    queue._recent_enqueues.clear()
    await tasks.sweep_stuck_generations()

    assert measurement.attempts() == 20
    assert measurement.duplicates() == 0
    assert measurement.rate() == 0.0
    # The duplicate is real work, it is just not counted as a duplicate attempt.
    assert len(bench.pool.created) == 10
    assert len(bench.pool.suppressed) == 10
    _report("cross-process handoff: 10 rows re-enqueued with empty tracker", measurement, bench.pool)


async def test_a_standby_replica_adds_zero_attempts(monkeypatch, bench):
    rows = [_row("postprocessing") for _ in range(10)]
    measurement = Measurement()

    # A standby replica does not run the sweep at all.
    assert measurement.attempts() == 0
    assert measurement.duplicates() == 0
    assert measurement.rate() is None

    await _sweeps(monkeypatch, bench, rows, sweeps=1)

    assert measurement.attempts() == 10
    assert measurement.duplicates() == 0
    assert measurement.rate() == 0.0
    _report("leadership: standby contributes 0, then one leader sweep", measurement, bench.pool)


async def test_window_expiry_resets_the_numerator(monkeypatch, bench):
    rows = [_row("postprocessing") for _ in range(10)]
    measurement = Measurement()

    await _sweeps(
        monkeypatch,
        bench,
        rows,
        sweeps=2,
        gap_seconds=queue._DUPLICATE_WINDOW_SECONDS + 1,
    )

    assert measurement.attempts() == 20
    assert measurement.duplicates() == 0
    _report("window expiry: 10 rows, sweeps 61 s apart", measurement, bench.pool)


async def test_scan_bound_caps_the_volume_per_sweep(monkeypatch, bench):
    rows = [_row("postprocessing") for _ in range(STUCK_SCAN_LIMIT)]
    measurement = Measurement()

    await _sweeps(monkeypatch, bench, rows, sweeps=1)

    assert measurement.attempts() == STUCK_SCAN_LIMIT
    _report("scan bound: 200 stuck rows, one sweep", measurement, bench.pool)


async def test_only_recoverable_rows_contribute_to_the_denominator(monkeypatch, bench):
    rows = [
        *[_row("postprocessing") for _ in range(10)],
        *[_row("queued") for _ in range(15)],
        *[_row("processing", provider_request_id="other_1") for _ in range(5)],
    ]
    measurement = Measurement()

    await _sweeps(monkeypatch, bench, rows, sweeps=2, gap_seconds=5)

    # 10 finalize + 15 submission hand-offs per sweep; in-progress, non-fal
    # rows are not enqueued.
    assert measurement.attempts() == 50
    assert measurement.duplicates() == 25
    assert measurement.per_job()["finalize_generation"] == {"attempts": 20, "duplicates": 10}
    assert measurement.per_job()["submit_generation"] == {"attempts": 30, "duplicates": 15}
    _report("mixed outcomes: 10 finalize + 15 submit + 5 untouched, 2 sweeps", measurement, bench.pool)


async def test_duplicate_attempts_are_not_always_duplicate_jobs(monkeypatch, bench):
    """`_job_id` hand-offs: the attempt is counted, ARQ suppresses the job."""
    measurement = Measurement()

    await queue.enqueue_preview_render("render-1")
    await queue.enqueue_preview_render("render-1")

    assert measurement.per_job()["run_preview_render"] == {"attempts": 2, "duplicates": 1}
    assert len(bench.pool.created) == 1
    assert len(bench.pool.suppressed) == 1

    await queue.enqueue_planning_job("job-1")
    await queue.enqueue_planning_job("job-1")

    assert measurement.per_job()["run_planning_job"] == {"attempts": 2, "duplicates": 1}
    assert len(bench.pool.created) == 2
    assert len(bench.pool.suppressed) == 2

    # Finalize uses a stable identity too, so the second hand-off is suppressed.
    await queue.enqueue_generation_finalize("gen-1")
    await queue.enqueue_generation_finalize("gen-1")

    assert measurement.per_job()["finalize_generation"] == {"attempts": 2, "duplicates": 1}
    assert len(bench.pool.created) == 3
    assert len(bench.pool.suppressed) == 3
    _report("job-id dedup: preview + planning + finalize, each twice", measurement, bench.pool)


async def test_production_task_dispatch_uses_stable_queue_level_dedup(monkeypatch, bench):
    measurement = Measurement()

    await queue.enqueue_production_task("run_voice_task", "task-1", dispatch_id="dispatch-1")
    await queue.enqueue_production_task("run_voice_task", "task-1", dispatch_id="dispatch-1")

    assert measurement.per_job()["run_voice_task"] == {"attempts": 2, "duplicates": 1}
    assert len(bench.pool.created) == 1
    assert len(bench.pool.suppressed) == 1
    # The persisted dispatch id fences duplicate admission attempts for the
    # same logical DAG task at ARQ as well as in the database state machine.
    _report("DAG dispatch: same task handed off twice", measurement, bench.pool)
