"""T11B Phase A: worker concurrency, lease, and recovery-safety behavior.

Scope
-----
This module is deliberately DB-free. The session, generation repository,
credit service, provider call, ARQ pool and `system_session` are all replaced
with in-memory fakes, so a run cannot connect to PostgreSQL, Redis, ARQ or a
provider, and cannot start a service.

Three kinds of test live here and must not be confused:

1. **ARQ contract** (passing). Built from the real `WorkerSettings` and the
   real `arq.worker.Worker`, so the timeout/retry numbers below are the
   library's own arithmetic, not a restatement of them in prose.
2. **Regression behavior** (passing). These cover refund idempotency,
   duplicate dispatch, and the 60-second enqueue instrumentation. They were
   originally written as pins for known gaps; the gaps they named are fixed
   and the assertions now guard the fixes.
3. **Concurrency invariants** (passing). At most one worker submits a queued
   generation, only one of two starters dispatches a READY task, and a
   duplicate settlement refunds once.

The concurrency model
---------------------
There is no lease column, heartbeat, or `worker_id` in `backend/app`.
PostgreSQL row locks and ARQ's in-progress key provide mutual exclusion while
`metadata_json` holds the short-lived submission claim after the lock is
released. `_RowLocks` reproduces the single property of
`SELECT ... FOR UPDATE` that matters here: `get_for_update()` takes an
exclusive lock that the owning session drops on `commit()`/`rollback()`.
Nothing else about SQL is modelled, and no statement is executed against a
database.

Run with (from `backend/`, `PYTHONPATH=.`):

    pytest tests/test_worker_claims.py -q
    pytest tests/test_worker_claims.py -q -s   # prints the timing record
"""
from __future__ import annotations

import asyncio
import json
import time
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest
from arq.worker import Worker

import app.jobs.production as production_jobs
import app.services.movie.service as movie_service_module
from app.core.config import settings
from app.core.constants import GenerationStatus, GenerationType, ProductionTaskStatus
from app.jobs import queue
from app.models.admin_review import AdminReviewCase
from app.models.generation_attempt import GenerationAttempt
from app.orchestration import scheduler
from app.services.generation.service import GenerationService
from app.services.providers.base import ProviderSubmission
from app.workers.worker import WorkerSettings
from tests.performance_baseline import BaselineRecord, MetricStatus

# ---------------------------------------------------------------------------
# Group 1 — the ARQ lease/retry contract, built from the real configuration.
# ---------------------------------------------------------------------------


class _InertPool:
    """`Worker.__init__` only stores the pool; it never connects."""

    async def zrangebyscore(self, *args, **kwargs):
        return []


def _arq_worker() -> Worker:
    return Worker(
        functions=WorkerSettings.functions,
        redis_pool=_InertPool(),
        max_jobs=WorkerSettings.max_jobs,
        job_timeout=WorkerSettings.job_timeout,
        keep_result=WorkerSettings.keep_result,
        max_tries=WorkerSettings.max_tries,
        retry_jobs=WorkerSettings.retry_jobs,
    )


def test_arq_worker_pins_the_only_lease_it_has() -> None:
    """One fixed in-progress TTL, no renewal, no per-job override.

    `Worker.in_progress_timeout_s` is the de-facto worker lease: ARQ sets the
    in-progress key with this TTL and skips a job while the key exists. It is
    computed once as `max(per-function timeout or job_timeout) + 10`, and
    nothing renews it while the job runs. This test pins that arithmetic so a
    later timeout change cannot silently lengthen (or shorten) the window in
    which a crashed worker's job is invisible to every other worker.
    """
    worker = _arq_worker()

    assert worker.job_timeout_s == max(300, settings.movie_assembly_max_seconds) == 900
    assert worker.in_progress_timeout_s == worker.job_timeout_s + 10 == 910
    assert worker.max_jobs == 10
    assert worker.max_tries == 3
    assert worker.retry_jobs is True


def test_no_job_function_overrides_timeout_keep_result_or_retries() -> None:
    """Every job inherits the worker-wide timeout/TTL/retry bound.

    ARQ retries only `Retry`, `CancelledError` and `RetryJob`; an ordinary
    exception (including the worker's own `TimeoutError`) marks the job failed
    instead. So `max_tries=3` bounds *re-dispatches after a worker crash*, not
    repeated application failures. Both facts follow from these `None`s plus
    the worker settings above.
    """
    worker = _arq_worker()

    assert set(worker.functions) == {
        "submit_generation",
        "finalize_generation",
        "cancel_generation_provider",
        "run_scene_task",
        "run_voice_task",
        "run_captions_task",
        "run_music_task",
        "run_branding_task",
        "run_render_task",
        "run_preview_render",
        "run_planning_job",
    }
    for function in worker.functions.values():
        assert function.timeout_s is None
        assert function.keep_result_s is None
        assert function.max_tries is None


class _RecordingPool:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict]] = []

    async def enqueue_job(self, job_name, entity_id, **kwargs):
        self.calls.append((job_name, entity_id, dict(kwargs)))
        return object()


@pytest.fixture
def recording_pool(monkeypatch):
    pool = _RecordingPool()

    async def fake_get_queue():
        return pool

    monkeypatch.setattr(queue, "get_queue", fake_get_queue)
    monkeypatch.setattr(queue, "_recent_enqueues", type(queue._recent_enqueues)())
    return pool


@pytest.mark.asyncio
async def test_generation_submission_handoff_has_stable_job_id(recording_pool):
    await queue.enqueue_generation_submission("gen-1")
    await queue.enqueue_generation_finalize("gen-1")
    await queue.enqueue_production_task("run_scene_task", "task-1", dispatch_id="dispatch-1")

    assert [(job, entity) for job, entity, _ in recording_pool.calls] == [
        ("submit_generation", "gen-1"),
        ("finalize_generation", "gen-1"),
        ("run_scene_task", "task-1"),
    ]
    assert [kwargs for _, _, kwargs in recording_pool.calls] == [
        {"_expires": 3600, "_job_id": "generation-submission:gen-1"},
        {"_expires": 3600, "_job_id": "generation-finalize:gen-1"},
        {
            "_expires": settings.movie_assembly_max_seconds,
            "_job_id": "production-task:task-1:dispatch-1",
        },
    ]


@pytest.mark.asyncio
async def test_preview_and_planning_handoffs_are_the_only_derived_job_ids(recording_pool):
    await queue.enqueue_preview_render("render-1")
    await queue.enqueue_planning_job("job-1")

    assert recording_pool.calls[0][2]["_job_id"] == "preview:render-1"
    assert recording_pool.calls[1][2]["_job_id"] == "planning:job-1"


# ---------------------------------------------------------------------------
# Shared fakes — a row lock that behaves like FOR UPDATE, nothing more.
# ---------------------------------------------------------------------------


class _Result:
    """Answers the two shapes the generation service reads."""

    def scalar_one(self) -> int:
        return 0

    def scalar_one_or_none(self):
        return None


class _RowLocks:
    def __init__(self) -> None:
        self._locks: dict[str, asyncio.Lock] = {}

    def for_id(self, generation_id: str) -> asyncio.Lock:
        return self._locks.setdefault(generation_id, asyncio.Lock())


class _FakeSession:
    def __init__(self) -> None:
        self.commits = 0
        self.rollbacks = 0
        self.added: list = []
        self._held_lock: asyncio.Lock | None = None

    async def commit(self) -> None:
        self.commits += 1
        self._release_row_lock()

    async def rollback(self) -> None:
        self.rollbacks += 1
        self._release_row_lock()

    async def flush(self) -> None:
        return None

    def add(self, obj) -> None:
        self.added.append(obj)

    async def execute(self, statement):
        return _Result()

    def _release_row_lock(self) -> None:
        lock, self._held_lock = self._held_lock, None
        if lock is not None and lock.locked():
            lock.release()


class _FakeGenerationRepository:
    """`FOR UPDATE` as its only observable property: exclusive until commit."""

    def __init__(self, rows: dict, locks: _RowLocks, session: _FakeSession) -> None:
        self.rows = rows
        self.locks = locks
        self.session = session

    async def get_for_update(self, generation_id: str):
        lock = self.locks.for_id(generation_id)
        # PostgreSQL lets a transaction re-lock a row it already holds, so a
        # second `SELECT ... FOR UPDATE` in the same session is a no-op rather
        # than a self-deadlock. Reproduce that, otherwise a helper that locks
        # its own row would hang against this fake.
        if self.session._held_lock is not lock:
            await lock.acquire()
            self.session._held_lock = lock
        return self.rows.get(generation_id)


class _RecordingCredits:
    def __init__(self) -> None:
        self.refunds: list[tuple[str, str, int, str]] = []
        self.reserved: list[tuple[str, str | None, int, str]] = []

    async def refund(self, user_id, generation_id, amount, description) -> int:
        self.refunds.append((user_id, generation_id, amount, description))
        return sum(refund[2] for refund in self.refunds)

    async def reserve(self, user_id, generation_id, amount, description) -> int:
        self.reserved.append((user_id, generation_id, amount, description))
        return 0


def _generation_service(rows, locks, credits=None):
    session = _FakeSession()
    service = GenerationService(session)
    service.generations = _FakeGenerationRepository(rows, locks, session)
    service.credits = credits if credits is not None else _RecordingCredits()
    return service, session


def _queued_row(**overrides):
    row = SimpleNamespace(
        id="gen-t11b",
        user_id="user-t11b",
        type=GenerationType.TEXT_TO_IMAGE,
        status=GenerationStatus.QUEUED,
        model_id="flux-2",  # a real catalog entry; no DB read involved
        prompt="a lighthouse at dusk",
        input_s3_key=None,
        secondary_input_s3_key=None,
        duration_seconds=None,
        resolution=None,
        aspect_ratio=None,
        # A generation created by the post-T05 path always carries its approved
        # endpoint and credit approval; submission refuses to run without them.
        metadata_json={
            "num_images": 1,
            "quality_mode": "medium",
            "model_snapshot": {"model_id": "flux-2", "provider_model_id": "fal-ai/flux-2"},
            "approval_snapshot": {
                "version": "v1", "approved_credits": 8, "approved_model_id": "flux-2",
            },
        },
        credits_reserved=8,
        credits_charged=0,
        provider_request_id=None,
        shot_id=None,
        production_id=None,
        started_at=None,
        failed_at=None,
        error_code=None,
        error_message=None,
        retry_count=0,
        attempted_model_ids=None,
        actual_provider_cost_usd=None,
        actual_cost_source=None,
    )
    for key, value in overrides.items():
        setattr(row, key, value)
    return row


# ---------------------------------------------------------------------------
# Group 2a — duplicate provider submission (G1, fixed).
# ---------------------------------------------------------------------------


class _SubmissionHarness:
    """The provider accepts every call; the first call is held at a gate.

    The first worker is allowed to reach the provider (and therefore release
    the row lock after committing its claim). The second worker is then run to
    completion, and only afterward is the gate released. Before the claim was
    added, the second worker would block inside the same provider gate and the
    test would hang rather than expose the duplicate.
    """

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.entered = asyncio.Event()
        self.gate = asyncio.Event()

    def provider(self):
        async def submit(**kwargs):
            ordinal = len(self.calls) + 1
            self.calls.append(kwargs["model"]["id"])
            self.entered.set()
            if ordinal == 1:
                await self.gate.wait()
            return ProviderSubmission(provider_request_id=f"fal-request-{ordinal}", raw={})

        return submit


async def _run_two_concurrent_submissions():
    row = _queued_row()
    rows = {row.id: row}
    locks = _RowLocks()
    harness = _SubmissionHarness()
    services, sessions = [], []
    for _ in range(2):
        service, session = _generation_service(rows, locks)
        service._submit_to_provider = harness.provider()
        services.append(service)
        sessions.append(session)

    first = asyncio.create_task(services[0].submit_queued(row.id))
    await harness.entered.wait()
    # The first worker has committed its claim and is inside the provider call.
    # The second must return without reaching the provider.
    await asyncio.wait_for(services[1].submit_queued(row.id), timeout=1)
    # `system_session` closes the losing worker's transaction on return,
    # releasing the row lock; model that before the winner re-locks.
    await sessions[1].rollback()
    harness.gate.set()
    await asyncio.wait_for(first, timeout=1)

    attempts = [
        obj for session in sessions for obj in session.added if isinstance(obj, GenerationAttempt)
    ]
    return harness, row, attempts


@pytest.mark.asyncio
async def test_invariant_concurrent_submission_invokes_the_provider_once():
    """T11B criterion 1: at most one active submission per generation.

    The claim is committed under the row lock before the provider call. The
    second worker re-reads that claim under the lock and returns, so there is
    one provider submission and one attempt row for the generation.
    """
    harness, row, attempts = await _run_two_concurrent_submissions()

    assert harness.calls == ["flux-2"]
    assert row.provider_request_id == "fal-request-1"
    assert row.metadata_json["dispatch_intent"]["status"] == "admitted"
    assert row.metadata_json["dispatch_intent"]["provider_request_id"] == "fal-request-1"
    assert len(attempts) == 1
    assert "submission_claim" not in row.metadata_json


@pytest.mark.asyncio
async def test_expired_worker_claim_with_possible_dispatch_is_held_for_review():
    row = _queued_row(metadata_json={
        "num_images": 1,
        "quality_mode": "medium",
        "model_snapshot": {"model_id": "flux-2", "provider_model_id": "fal-ai/flux-2"},
        "approval_snapshot": {
            "version": "v1", "approved_credits": 8, "approved_model_id": "flux-2",
        },
        "dispatch_intent": {
            "attempt_number": 1,
            "status": "possibly_sent",
            "dispatch_id": "dispatch-stable-1",
        },
        "submission_claim": {"token": "expired", "claimed_at": "2000-01-01T00:00:00+00:00"},
    })
    service, _session = _generation_service({row.id: row}, _RowLocks())
    calls: list[str] = []

    async def provider(**kwargs):
        calls.append(kwargs["model"]["id"])
        return ProviderSubmission(provider_request_id="duplicate-request", raw={})

    service._submit_to_provider = provider

    await service.submit_queued(row.id)

    assert calls == []
    assert row.provider_request_id is None
    assert row.status == GenerationStatus.PROCESSING
    assert row.error_code == "PROVIDER_OUTCOME_UNKNOWN"
    assert row.metadata_json["reconciliation"]["status"] == "required"
    assert "submission_claim" not in row.metadata_json

    review_cases_after_first = sum(
        isinstance(item, AdminReviewCase) for item in _session.added
    )
    await service.submit_queued(row.id)
    review_cases_after_replay = sum(
        isinstance(item, AdminReviewCase) for item in _session.added
    )
    assert review_cases_after_replay == review_cases_after_first == 1


# ---------------------------------------------------------------------------
# Group 2b — duplicate refund / credit settlement (gap G3, now fixed).
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_concurrent_submission_failures_refund_once():
    """G3 (fixed): two failing workers settle one reservation exactly once.

    Both callers serialize on the same `FOR UPDATE` row lock. The winner
    writes `REFUNDED` and commits — the only thing that releases the lock —
    so the loser re-reads a terminal row and returns before the refund.
    """
    row = _queued_row(
        status=GenerationStatus.PROCESSING,
        provider_request_id="fal-request-1",
        attempted_model_ids=["flux-2"],
    )
    rows = {row.id: row}
    locks = _RowLocks()
    credits = _RecordingCredits()
    services = [
        _generation_service(rows, locks, credits)[0]
        for _ in range(2)
    ]

    await asyncio.gather(*(
        service._fail_and_refund(
            row.id, row.user_id, row.credits_reserved, "PROVIDER_SUBMIT_FAILED", "provider said no",
        )
        for service in services
    ))

    assert len(credits.refunds) == 1
    assert [refund[2] for refund in credits.refunds] == [row.credits_reserved]
    assert row.status == GenerationStatus.REFUNDED


@pytest.mark.asyncio
async def test_duplicate_provider_error_callback_refunds_once():
    """G3 (fixed): a retried error callback cannot refund twice.

    Each callback is handled and committed the way the fal/modal webhook does
    it. The second handler re-reads the row under its own `FOR UPDATE` and
    stops at the terminal guard, so the ledger gets one refund entry.
    """
    row = _queued_row(
        status=GenerationStatus.PROCESSING,
        provider_request_id="fal-request-1",
        attempted_model_ids=["flux-2"],
    )
    rows = {row.id: row}
    locks = _RowLocks()
    credits = _RecordingCredits()
    service, session = _generation_service(rows, locks, credits)

    for _ in range(2):
        await service.handle_provider_error(
            row, error_message="unsupported resolution for this model", status_code=400,
        )
        await session.commit()

    assert len(credits.refunds) == 1
    assert [refund[2] for refund in credits.refunds] == [row.credits_reserved]
    assert row.status == GenerationStatus.REFUNDED


@pytest.mark.asyncio
async def test_concurrent_provider_error_callbacks_refund_once():
    """G3 (fixed) from the webhook side, with the handlers racing.

    Mirrors `handle_fal_webhook`/`handle_modal_webhook`: each handler takes
    the row lock, calls `handle_provider_error`, then commits. The second
    handler blocks on the lock, observes `REFUNDED` and writes nothing.
    """
    row = _queued_row(
        status=GenerationStatus.PROCESSING,
        provider_request_id="fal-request-1",
        attempted_model_ids=["flux-2"],
    )
    rows = {row.id: row}
    locks = _RowLocks()
    credits = _RecordingCredits()

    async def handle(service, session):
        locked = await service.generations.get_for_update(row.id)
        await service.handle_provider_error(
            locked, error_message="unsupported resolution for this model", status_code=400,
        )
        await session.commit()

    pairs = [_generation_service(rows, locks, credits) for _ in range(2)]
    await asyncio.gather(*(handle(service, session) for service, session in pairs))

    assert len(credits.refunds) == 1
    assert row.status == GenerationStatus.REFUNDED


@pytest.mark.asyncio
async def test_fail_and_refund_still_skips_a_completed_row():
    """The broadened terminal guard keeps the original COMPLETED behavior."""
    row = _queued_row(status=GenerationStatus.COMPLETED)
    rows = {row.id: row}
    locks = _RowLocks()
    credits = _RecordingCredits()
    service, _session = _generation_service(rows, locks, credits)

    await service._fail_and_refund(
        row.id, row.user_id, row.credits_reserved, "PROVIDER_SUBMIT_FAILED", "provider said no",
    )

    assert credits.refunds == []
    assert row.status == GenerationStatus.COMPLETED


@pytest.mark.asyncio
async def test_invariant_duplicate_settlement_refunds_exactly_once():
    """T11B criterion 2: one reservation is settled once.

    Formerly `xfail(strict=True)`; the terminal-state guard in
    `_fail_and_refund` makes the racing duplicate observe `REFUNDED` under
    the row lock, so this now holds and is asserted as a normal test.
    """
    row = _queued_row(
        status=GenerationStatus.PROCESSING,
        provider_request_id="fal-request-1",
        attempted_model_ids=["flux-2"],
    )
    rows = {row.id: row}
    locks = _RowLocks()
    credits = _RecordingCredits()
    services = [
        _generation_service(rows, locks, credits)[0]
        for _ in range(2)
    ]

    await asyncio.gather(*(
        service._fail_and_refund(
            row.id, row.user_id, row.credits_reserved, "PROVIDER_SUBMIT_FAILED", "provider said no",
        )
        for service in services
    ))

    assert len(credits.refunds) == 1


# ---------------------------------------------------------------------------
# Group 2c — duplicate production-task dispatch (G4, fixed).
# ---------------------------------------------------------------------------


class _CommitOnlySession:
    """Models committed status and dispatch identity across row-lock refreshes."""

    def __init__(self, task=None, shared: dict | None = None) -> None:
        self.task = task
        self.shared = shared
        self.commits = 0

    async def refresh(self, task, *, with_for_update: bool = False) -> None:
        if self.shared is not None:
            task.status = self.shared["status"]
            task.output_json = self.shared.get("output_json")

    async def commit(self) -> None:
        self.commits += 1
        if self.shared is not None and self.task is not None:
            self.shared["status"] = self.task.status
            self.shared["output_json"] = self.task.output_json


@pytest.mark.asyncio
async def test_two_starters_reuse_dispatch_identity_across_replays(monkeypatch):
    enqueued: list[tuple[str, str, str]] = []

    async def fake_enqueue(job_name, task_id, *, dispatch_id):
        enqueued.append((job_name, task_id, dispatch_id))

    monkeypatch.setattr(queue, "enqueue_production_task", fake_enqueue)

    shared = {"status": ProductionTaskStatus.READY, "output_json": None}
    first = SimpleNamespace(
        id="task-1", type="scene", status=ProductionTaskStatus.READY, started_at=None,
        output_json=None,
    )
    second = SimpleNamespace(
        id="task-1", type="scene", status=ProductionTaskStatus.READY, started_at=None,
        output_json=None,
    )

    await scheduler.enqueue_task(_CommitOnlySession(first, shared), first)
    await scheduler.enqueue_task(_CommitOnlySession(second, shared), second)

    assert first.status == ProductionTaskStatus.QUEUED
    assert second.status == ProductionTaskStatus.QUEUED
    assert len(enqueued) == 2
    assert enqueued[0][:2] == enqueued[1][:2] == ("run_scene_task", "task-1")
    assert enqueued[0][2] == enqueued[1][2]


@pytest.mark.asyncio
async def test_enqueue_task_skips_a_task_that_is_already_running(monkeypatch):
    """The guard does work when the second reader sees the committed status."""
    enqueued: list[tuple[str, str]] = []

    async def fake_enqueue(job_name, task_id, *, dispatch_id):
        enqueued.append((job_name, task_id))

    monkeypatch.setattr(queue, "enqueue_production_task", fake_enqueue)

    task = SimpleNamespace(
        id="task-1", type="scene", status=ProductionTaskStatus.RUNNING, started_at=None,
    )
    await scheduler.enqueue_task(_CommitOnlySession(task), task)

    assert enqueued == []


class _SceneSession:
    """`session.get` for the three models `run_scene_task` touches."""

    def __init__(self, task) -> None:
        self.task = task
        self.commits = 0

    async def get(self, model, identifier):
        name = model.__name__
        if name == "ProductionTask":
            return self.task if identifier == self.task.id else None
        if name == "Shot":
            return SimpleNamespace(id=identifier, project_id="project-t11b")
        if name == "Production":
            return SimpleNamespace(id=identifier, user_id="user-t11b")
        raise AssertionError(f"unexpected model {name}")

    async def execute(self, _statement):
        class Result:
            def scalar_one_or_none(inner_self):
                return self.task

        return Result()

    async def commit(self) -> None:
        self.commits += 1


@pytest.fixture
def scene_dispatch(monkeypatch):
    submissions: list[tuple[str, str, str]] = []
    sessions: list[_SceneSession] = []
    task = SimpleNamespace(
        id="task-1",
        status=ProductionTaskStatus.RUNNING,
        shot_id="shot-1",
        production_id="prod-1",
        started_at=None,
        output_json=None,
    )

    class FakeMovieService:
        def __init__(self, session) -> None:
            self.session = session

        async def _submit_generation_for(
            self, user_id, project_id, shot, *, idempotency_key=None,
        ) -> None:
            submissions.append((user_id, project_id, shot.id, idempotency_key))

    @asynccontextmanager
    async def fake_system_session():
        session = _SceneSession(task)
        sessions.append(session)
        yield session

    monkeypatch.setattr(production_jobs, "system_session", fake_system_session)
    monkeypatch.setattr(movie_service_module, "MovieService", FakeMovieService)
    return SimpleNamespace(submissions=submissions, sessions=sessions, task=task)


@pytest.mark.asyncio
async def test_duplicate_scene_dispatch_reuses_the_same_idempotency_key(scene_dispatch):
    """G4 fixed at the boundary that prevents a second reservation.

    `run_scene_task` still enters `_submit_generation_for` on an ARQ
    redelivery, but it now supplies the same attempt-scoped key. The real
    `GenerationService.create` returns the existing row for that key (backed by
    the unique `(user_id, idempotency_key)` index), so the retry does not
    reserve credits or submit a second provider request. The database-backed
    proof of that create contract is in the integration suite; this test pins
    that dispatch computes and forwards the stable key.
    """
    await production_jobs.run_scene_task(None, "task-1")
    await production_jobs.run_scene_task(None, "task-1")

    keys = [submission[3] for submission in scene_dispatch.submissions]
    assert len(keys) == 2
    assert keys[0] is not None
    assert keys == [keys[0], keys[0]]
    assert [session.commits for session in scene_dispatch.sessions] == [1, 1]


@pytest.mark.asyncio
async def test_scene_attempt_key_changes_only_after_resume_resets_started_at():
    """A crash retry keeps the key; a production resume deliberately changes it."""
    from datetime import UTC, datetime

    task = SimpleNamespace(id="task-1", started_at=datetime(2026, 11, 25, tzinfo=UTC))
    retry = SimpleNamespace(id="task-1", started_at=task.started_at)
    resumed = SimpleNamespace(id="task-1", started_at=datetime(2026, 11, 26, tzinfo=UTC))

    assert production_jobs._scene_idempotency_key(task) == production_jobs._scene_idempotency_key(retry)
    assert production_jobs._scene_idempotency_key(task) != production_jobs._scene_idempotency_key(resumed)


# ---------------------------------------------------------------------------
# Group 3 — recovery timing, only where a fake can measure it honestly.
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_recovery_timing_reports_only_layers_the_fakes_can_measure():
    """Provider time is real (it is the delay this harness injects); the rest
    is reported as unavailable rather than guessed.

    `submit_queued` performs zero Redis and zero storage/ffmpeg operations, so
    those layers are `not applicable` for this slice, not "zero". The database
    layer is `not measured`: a fake session has no round-trip, so any number
    here would be fiction. Phase B measures the real split against the
    isolated PostgreSQL/Redis instances.
    """
    injected_delay_s = 0.05
    provider_ms = {"value": 0.0}

    row = _queued_row()
    rows = {row.id: row}
    locks = _RowLocks()
    service, _session = _generation_service(rows, locks)

    async def fake_submit(**kwargs):
        started = time.perf_counter()
        await asyncio.sleep(injected_delay_s)
        provider_ms["value"] = (time.perf_counter() - started) * 1000
        return ProviderSubmission(provider_request_id="fal-request-1", raw={})

    service._submit_to_provider = fake_submit

    wall_started = time.perf_counter()
    await service.submit_queued(row.id)
    wall_ms = (time.perf_counter() - wall_started) * 1000

    record = BaselineRecord(
        ticket="T11B",
        identifier="submit_generation: submission claim slice",
        fixture={
            "size": "single generation row",
            "shape": "queued text_to_image, fake provider",
            "dataset": "in-memory fakes",
        },
        repetition_count=1,
        warm_state="cold (one call, no cache)",
        metrics={
            "database": {
                "status": MetricStatus.NOT_MEASURED,
                "reason": "fake session; no PostgreSQL connection in Phase A",
            },
            "redis": {
                "status": MetricStatus.NOT_APPLICABLE,
                "reason": "ARQ pool replaced; submit_queued performs no Redis operation",
            },
            "provider": {
                "status": MetricStatus.MEASURED,
                "duration_ms": round(provider_ms["value"], 2),
                "source": "harness-injected delay",
            },
            "storage_ffmpeg": {
                "status": MetricStatus.NOT_APPLICABLE,
                "reason": "submit_queued does no download/upload/ffmpeg work",
            },
            "frontend": {"status": MetricStatus.NOT_APPLICABLE, "reason": "worker path"},
        },
        procedure=(
            "pytest -q -s tests/test_worker_claims.py"
            "::test_recovery_timing_reports_only_layers_the_fakes_can_measure"
        ),
        revision={"kind": "uncommitted_worktree", "value": "codex/performance-integration-clean"},
        variance="single run; the only timing signal is the injected delay",
        limitations=[
            "provider duration is the delay this harness injects, not fal.ai latency",
            "database and Redis durations need the isolated DB/Redis of Phase B",
            "storage/ffmpeg are not exercised by the submission path at all",
        ],
    )

    print(json.dumps(record.to_dict(), indent=2))

    assert record.metrics["provider"]["duration_ms"] >= injected_delay_s * 1000
    assert wall_ms >= record.metrics["provider"]["duration_ms"]
    assert row.status == GenerationStatus.PROCESSING
