"""Query-shape and behaviour regression tests for the DAG scheduler.

`orchestration/scheduler.py::on_task_completed` runs once per finished task, so
anything it does per task is multiplied by every task of every production.

The instrumented measurements this file now pins showed the original
implementation was O(N) work per completion, and therefore O(N^2) over a whole
production:

  * `evaluate_and_unlock` loaded the upstream `ProductionTask` rows (every
    column, including `output_json`) once per downstream task, only to read
    their statuses;
  * the "did anything fail?" check reloaded the production's entire task list
    on every successful completion;
  * `_maybe_finalize_production` reloaded that list a second time;
  * `_fail_downstream` issued one downstream query per visited node.

These tests pin the fixed shape (statement count and rows touched do not grow
with the production's task count on the success path) and the behaviour that
must not change: readiness transitions, enqueue dispatch, failure propagation
that stops at already-terminal tasks, production finalization, tenant scoping
and duplicate-completion idempotency.

They run against the migrated local PostgreSQL schema inside a rolled-back
transaction. The engine is NullPool because pooled asyncpg connections cannot
be shared across pytest-asyncio's per-test event loops (same pattern as
test_query_counts.py). They skip cleanly when PostgreSQL is unavailable.
"""
from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import settings as app_settings
from app.core.constants import ProductionStatus, ProductionTaskStatus, ProductionTaskType
from app.models.production import Production
from app.models.production_task import ProductionTask
from app.models.project import Project
from app.orchestration import dag, scheduler
from tests.query_counter import QueryLog, capture_queries

from .conftest import new_id

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

USER_ID = f"user_sched_{uuid4().hex[:20]}"


def _now() -> datetime:
    return datetime.now(timezone.utc)


@pytest_asyncio.fixture(scope="module")
async def db_engine():
    engine = create_async_engine(
        app_settings.database_url,
        poolclass=NullPool,
        connect_args={
            "server_settings": {"app.is_system_context": "true", "app.current_user_id": ""}
        },
    )
    try:
        async with engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
    except Exception as exc:  # noqa: BLE001 - a missing local DB is a skip, not a failure
        await engine.dispose()
        pytest.skip(f"PostgreSQL is not reachable: {exc}")
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def db_session(db_engine):
    async with db_engine.connect() as connection:
        outer = await connection.begin()
        session = AsyncSession(
            bind=connection,
            expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        )
        try:
            yield session
        finally:
            await session.close()
            if outer.is_active:
                await outer.rollback()


@pytest.fixture(autouse=True)
def enqueued(monkeypatch):
    """`enqueue_task` -> app.jobs.queue.enqueue_production_task. ARQ is not part
    of these tests, and the default settings' Redis hostname is the Docker
    service name, so leaving it unpatched would hang on connect."""
    calls: list[tuple[str, str]] = []

    async def _fake(job_name: str, task_id: str, *, dispatch_id: str) -> None:
        calls.append((job_name, task_id))

    monkeypatch.setattr("app.jobs.queue.enqueue_production_task", _fake)
    return calls


class SeededProduction:
    """One production whose DAG mirrors executor.py's real shape:
    N independent SCENE roots -> VOICE -> CAPTIONS, plus independent MUSIC and
    BRANDING roots, all joined by RENDER."""

    def __init__(self, production: Production, project: Project, rows: dict[str, ProductionTask]):
        self.production = production
        self.project = project
        self.rows = rows

    @property
    def scene_count(self) -> int:
        return sum(1 for key in self.rows if key.startswith("scene_"))


async def _seed(
    session: AsyncSession,
    *,
    scenes: int,
    scene_status: str,
) -> SeededProduction:
    project = Project(
        id=new_id("proj"), user_id=USER_ID, title="Scheduler perf", status="ready"
    )
    session.add(project)
    await session.flush()

    production = Production(
        id=new_id("prod"),
        project_id=project.id,
        user_id=USER_ID,
        status=ProductionStatus.RUNNING,
        planning_status="completed",
        execution_status="running",
    )
    session.add(production)
    await session.flush()

    spec = dag.DagSpec()
    for index in range(1, scenes + 1):
        spec.add_task(
            f"scene_{index}",
            dag.TaskSpec(
                type=ProductionTaskType.SCENE,
                scene_number=index,
                initial_status=scene_status,
            ),
        )
    for key, task_type in (
        ("voice", ProductionTaskType.VOICE),
        ("captions", ProductionTaskType.CAPTIONS),
        ("music", ProductionTaskType.MUSIC),
        ("branding", ProductionTaskType.BRANDING),
    ):
        # Roots start READY; anything with an upstream edge starts BLOCKED
        # (TaskSpec(initial_status=None) -> computed at materialization).
        spec.add_task(key, dag.TaskSpec(type=task_type))
    spec.add_task("render", dag.TaskSpec(type=ProductionTaskType.RENDER))
    for index in range(1, scenes + 1):
        spec.add_edge(f"scene_{index}", "voice")
    spec.add_edge("voice", "captions")
    for key in [
        *(f"scene_{index}" for index in range(1, scenes + 1)),
        "voice",
        "captions",
        "music",
        "branding",
    ]:
        spec.add_edge(key, "render")

    rows = await dag.materialize_dag(
        session,
        spec,
        production_id=production.id,
        project_id=project.id,
        user_id=USER_ID,
    )
    return SeededProduction(production, project, rows)


async def _task(session: AsyncSession, seeded: SeededProduction, key: str) -> ProductionTask:
    """Current ORM instance for a seeded task.

    Captures call `session.expunge_all()` to simulate a job's fresh session, so
    the objects stored at seed time can be detached and stale; re-fetching (and
    replacing the stored reference) keeps assertions honest."""
    task = await session.get(ProductionTask, seeded.rows[key].id)
    seeded.rows[key] = task
    return task


async def _mark(
    session: AsyncSession,
    seeded: SeededProduction,
    keys: list[str],
    status: str,
) -> None:
    """Persist a status directly — the same thing jobs/production.py does before
    calling the scheduler."""
    for key in keys:
        task = await _task(session, seeded, key)
        task.status = status
        task.completed_at = _now() if ProductionTaskStatus(status).is_terminal else None
    await session.commit()


async def _complete_scene(session: AsyncSession, seeded: SeededProduction) -> tuple[QueryLog, str]:
    """Complete the last outstanding SCENE so VOICE becomes READY."""
    scenes = seeded.scene_count
    await _mark(
        session,
        seeded,
        [f"scene_{index}" for index in range(1, scenes)],
        ProductionTaskStatus.COMPLETED,
    )
    target_id = seeded.rows[f"scene_{scenes}"].id
    await _mark(session, seeded, [f"scene_{scenes}"], ProductionTaskStatus.COMPLETED)
    # A job runs in its own session with an empty identity map; clear this one
    # so reads issue SQL instead of returning cached objects.
    session.expunge_all()
    with capture_queries(session) as log:
        await scheduler.on_task_completed(session, target_id, success=True)
    return log, target_id


async def _complete_voice(session: AsyncSession, seeded: SeededProduction) -> tuple[QueryLog, str]:
    """Complete VOICE so CAPTIONS unlocks (RENDER still waits on CAPTIONS)."""
    scenes = seeded.scene_count
    await _mark(
        session,
        seeded,
        [f"scene_{index}" for index in range(1, scenes + 1)],
        ProductionTaskStatus.COMPLETED,
    )
    await _mark(session, seeded, ["voice"], ProductionTaskStatus.RUNNING)
    voice_id = seeded.rows["voice"].id
    await _mark(session, seeded, ["voice"], ProductionTaskStatus.COMPLETED)
    session.expunge_all()
    with capture_queries(session) as log:
        await scheduler.on_task_completed(session, voice_id, success=True)
    return log, voice_id


async def _fail_scene(session: AsyncSession, seeded: SeededProduction) -> tuple[QueryLog, str]:
    """Fail the last outstanding SCENE with the independent roots finished."""
    scenes = seeded.scene_count
    await _mark(
        session,
        seeded,
        [f"scene_{index}" for index in range(1, scenes)],
        ProductionTaskStatus.COMPLETED,
    )
    # MUSIC/BRANDING are independent roots and normally finish on their own;
    # completing them isolates the failure path from "finalization deferred".
    await _mark(session, seeded, ["music", "branding"], ProductionTaskStatus.COMPLETED)
    target_id = seeded.rows[f"scene_{scenes}"].id
    await _mark(session, seeded, [f"scene_{scenes}"], ProductionTaskStatus.RUNNING)
    # jobs/production.py records the provider error on the row before handing the
    # completion over; the scheduler reads it from there.
    failed = await _task(session, seeded, f"scene_{scenes}")
    failed.status = ProductionTaskStatus.FAILED
    failed.error = "provider rejected the scene"
    failed.completed_at = _now()
    await session.commit()
    session.expunge_all()
    with capture_queries(session) as log:
        await scheduler.on_task_completed(
            session, target_id, success=False, error="provider rejected the scene"
        )
    return log, target_id


async def test_scene_completion_query_shape_does_not_grow(db_session: AsyncSession, enqueued):
    small_seed = await _seed(db_session, scenes=3, scene_status=ProductionTaskStatus.RUNNING)
    large_seed = await _seed(db_session, scenes=12, scene_status=ProductionTaskStatus.RUNNING)
    small, _ = await _complete_scene(db_session, small_seed)
    small_enqueues = list(enqueued)
    enqueued.clear()
    large, _ = await _complete_scene(db_session, large_seed)

    # Expected per successful completion: load the completed task, load its
    # direct downstream, one grouped readiness aggregate for those downstream
    # tasks, UPDATE the newly-ready task, UPDATE the enqueued task, and one
    # bounded "did anything fail?" probe. Nothing may return a row per task.
    # Durable dispatch adds a locked refresh, a prepared-intent commit, and a
    # post-admission refresh/commit. Terminal DAG handoff recovery adds the two
    # bounded recovery reads. The count remains independent of DAG size.
    assert small.total == large.total == 11, f"{small.summary()}\n{large.summary()}"
    assert small.total_rows == large.total_rows == 10, (
        f"completion rows touched grew with the task count:\n"
        f"3 scenes:\n{small.summary()}\n12 scenes:\n{large.summary()}"
    )
    probe_sql = "status = $"
    assert small.rows_matching(probe_sql) == large.rows_matching(probe_sql) <= 1

    # Behaviour: only VOICE unlocks; CAPTIONS/RENDER still wait on it.
    assert small_enqueues == [("run_voice_task", small_seed.rows["voice"].id)]
    voice = await _task(db_session, large_seed, "voice")
    # READY -> QUEUED follows durable intent and queue admission. Only the
    # registered ARQ worker may move it to RUNNING.
    assert voice.status == ProductionTaskStatus.QUEUED
    assert (await _task(db_session, large_seed, "captions")).status == ProductionTaskStatus.BLOCKED
    assert (await _task(db_session, large_seed, "render")).status == ProductionTaskStatus.BLOCKED
    assert enqueued == [("run_voice_task", large_seed.rows["voice"].id)]


async def test_voice_completion_query_shape_does_not_grow(db_session: AsyncSession, enqueued):
    small_seed = await _seed(db_session, scenes=3, scene_status=ProductionTaskStatus.RUNNING)
    large_seed = await _seed(db_session, scenes=12, scene_status=ProductionTaskStatus.RUNNING)
    small, _ = await _complete_voice(db_session, small_seed)
    enqueued.clear()
    large, _ = await _complete_voice(db_session, large_seed)

    # Durable dispatch adds the same fixed two-query handoff on completion, and
    # terminal handoff recovery the same two bounded recovery reads.
    assert small.total == large.total == 11, f"{small.summary()}\n{large.summary()}"
    assert small.total_rows == large.total_rows == 10, f"{small.summary()}\n{large.summary()}"
    # CAPTIONS unlocks; RENDER still has the (READY, not terminal) CAPTIONS
    # outstanding, so exactly one task is dispatched.
    captions = await _task(db_session, large_seed, "captions")
    assert captions.status == ProductionTaskStatus.QUEUED
    assert (await _task(db_session, large_seed, "render")).status == ProductionTaskStatus.BLOCKED
    assert enqueued == [("run_captions_task", captions.id)]


async def test_failure_propagation_and_finalization(db_session: AsyncSession, enqueued):
    seeded = await _seed(db_session, scenes=4, scene_status=ProductionTaskStatus.RUNNING)
    other = await _seed(db_session, scenes=2, scene_status=ProductionTaskStatus.RUNNING)
    log, target_id = await _fail_scene(db_session, seeded)
    enqueued.clear()

    for key in ("voice", "captions", "render"):
        task = await _task(db_session, seeded, key)
        assert task.status == ProductionTaskStatus.FAILED, key
        assert task.error == f"upstream task {target_id} failed", key
        assert task.completed_at is not None, key
    # Failure stops at terminal tasks: the already-completed scenes are intact.
    for index in range(1, 4):
        assert (
            await _task(db_session, seeded, f"scene_{index}")
        ).status == ProductionTaskStatus.COMPLETED

    # The production and its project are finalized as failed with the task's
    # error, through the non-RENDER failure branch.
    production = await db_session.get(Production, seeded.production.id)
    assert production.status == ProductionStatus.FAILED
    assert production.error == "provider rejected the scene"
    project = await db_session.get(Project, seeded.project.id)
    assert project.status == "failed"
    assert project.error_message == "provider rejected the scene"

    # A different production's tasks are never touched by this walk.
    for key in other.rows:
        assert (
            await _task(db_session, other, key)
        ).status != ProductionTaskStatus.FAILED, key

    # Bounded work: the completed task, one adjacency projection, one
    # id/status projection, the rows to fail, one UPDATE per failed task (3),
    # then finalization: production, non-terminal count, failed projection,
    # project, and the two final UPDATEs. Nothing here is per-task-in-the-DAG.
    assert log.total == 18, log.summary()


async def test_failure_statement_count_does_not_grow(db_session: AsyncSession):
    """The failure walk is adjacency-driven: its statement count is fixed, and
    only two statements ever load full task rows (the failing task itself and
    the tasks being failed), never the production's whole task list."""
    small_seed = await _seed(db_session, scenes=3, scene_status=ProductionTaskStatus.RUNNING)
    large_seed = await _seed(db_session, scenes=12, scene_status=ProductionTaskStatus.RUNNING)
    small, _ = await _fail_scene(db_session, small_seed)
    large, _ = await _fail_scene(db_session, large_seed)

    assert small.total == large.total == 18, (
        f"failure handling statement count grew with the task count:\n"
        f"3 scenes:\n{small.summary()}\n12 scenes:\n{large.summary()}"
    )
    # Rows still scale with the number of dependency *edges* (two projected
    # columns each) — documented, and far cheaper than loading whole task rows,
    # including output_json, per completion.
    assert len(small.statements_matching("output_json")) == 3, small.summary()
    assert len(large.statements_matching("output_json")) == 3, large.summary()
    # With 12 scenes the DAG contains 29 edges (two projected columns each),
    # plus fixed task/finalization rows. Keep this bounded well below loading
    # full rows for every dependency traversal.
    assert large.total_rows < 70, large.summary()


async def test_failure_walk_stops_at_terminal_tasks(db_session: AsyncSession):
    """A completed task in the middle of a chain must not be failed, and its own
    dependents must not be failed through it — the original BFS semantics."""

    async def seed_chain(statuses: list[str]) -> tuple[Production, dict[str, ProductionTask]]:
        project = Project(
            id=new_id("proj"), user_id=USER_ID, title="Scheduler chain", status="ready"
        )
        db_session.add(project)
        await db_session.flush()
        production = Production(
            id=new_id("prod"),
            project_id=project.id,
            user_id=USER_ID,
            status=ProductionStatus.RUNNING,
        )
        db_session.add(production)
        await db_session.flush()
        spec = dag.DagSpec()
        keys = ["a", "b", "c", "d"]
        for key, status in zip(keys, statuses):
            spec.add_task(key, dag.TaskSpec(type=ProductionTaskType.SCENE, initial_status=status))
        for upstream, downstream in zip(keys, keys[1:]):
            spec.add_edge(upstream, downstream)
        rows = await dag.materialize_dag(
            db_session,
            spec,
            production_id=production.id,
            project_id=project.id,
            user_id=USER_ID,
        )
        return production, rows

    stop = ProductionTaskStatus.COMPLETED
    production, rows = await seed_chain(
        [ProductionTaskStatus.RUNNING, stop, ProductionTaskStatus.BLOCKED, ProductionTaskStatus.BLOCKED]
    )
    target = await db_session.get(ProductionTask, rows["a"].id)
    target.status = ProductionTaskStatus.FAILED
    target.error = "a failed"
    target.completed_at = _now()
    await db_session.commit()
    db_session.expunge_all()
    await scheduler.on_task_completed(
        db_session, rows["a"].id, success=False, error="a failed"
    )
    statuses = {
        key: (await db_session.get(ProductionTask, rows[key].id)).status for key in rows
    }
    assert statuses == {
        "a": ProductionTaskStatus.FAILED,
        "b": ProductionTaskStatus.COMPLETED,
        "c": ProductionTaskStatus.READY,  # unlocked at build time by completed b
        "d": ProductionTaskStatus.BLOCKED,
    }

    # Same chain with the middle node still BLOCKED: the failure must reach
    # every non-terminal task downstream of the failure.
    production, rows = await seed_chain(
        [ProductionTaskStatus.RUNNING, ProductionTaskStatus.BLOCKED, ProductionTaskStatus.BLOCKED, ProductionTaskStatus.BLOCKED]
    )
    target = await db_session.get(ProductionTask, rows["a"].id)
    target.status = ProductionTaskStatus.FAILED
    target.completed_at = _now()
    await db_session.commit()
    db_session.expunge_all()
    await scheduler.on_task_completed(db_session, rows["a"].id, success=False, error="a failed")
    for key in ("b", "c", "d"):
        task = await db_session.get(ProductionTask, rows[key].id)
        assert task.status == ProductionTaskStatus.FAILED, key
        assert task.error == f"upstream task {rows['a'].id} failed", key


async def test_duplicate_completion_is_idempotent(db_session: AsyncSession, enqueued):
    seeded = await _seed(db_session, scenes=3, scene_status=ProductionTaskStatus.RUNNING)
    _log, target_id = await _complete_scene(db_session, seeded)
    first_enqueues = list(enqueued)
    enqueued.clear()

    # A retried webhook / duplicate callback re-delivers the same completion.
    db_session.expunge_all()
    await scheduler.on_task_completed(db_session, target_id, success=True)

    assert first_enqueues == [("run_voice_task", seeded.rows["voice"].id)]
    assert enqueued == []  # nothing is dispatched twice
    voice = await _task(db_session, seeded, "voice")
    # Concurrent replays retain one dispatch identity; queue dedupe prevents a
    # second logical worker job while the row stays durably queued.
    assert voice.status == ProductionTaskStatus.QUEUED


async def test_unlock_pass_after_materialize_is_one_aggregate(
    db_session: AsyncSession, enqueued
):
    """A production whose scenes were all skipped at build time must unlock
    VOICE during materialization with one aggregate, not one query per blocked
    task."""
    with capture_queries(db_session) as small:
        small_seed = await _seed(db_session, scenes=3, scene_status=ProductionTaskStatus.SKIPPED)
    # Flush the materialization's own UPDATE outside the capture; otherwise it
    # lands in the next measurement and skews the comparison.
    await db_session.commit()
    with capture_queries(db_session) as large:
        large_seed = await _seed(db_session, scenes=12, scene_status=ProductionTaskStatus.SKIPPED)
    await db_session.commit()

    assert small.total == large.total == 5, f"{small.summary()}\n{large.summary()}"
    assert (await _task(db_session, small_seed, "voice")).status == ProductionTaskStatus.READY
    assert (await _task(db_session, large_seed, "voice")).status == ProductionTaskStatus.READY
    # Materialization never enqueues: dispatch is `start_production`'s job.
    assert enqueued == []


async def test_render_completion_finalizes_production(db_session: AsyncSession):
    seeded = await _seed(db_session, scenes=2, scene_status=ProductionTaskStatus.RUNNING)
    scenes = seeded.scene_count
    await _mark(
        db_session,
        seeded,
        [f"scene_{index}" for index in range(1, scenes + 1)],
        ProductionTaskStatus.COMPLETED,
    )
    await _mark(db_session, seeded, ["voice", "captions"], ProductionTaskStatus.COMPLETED)
    await _mark(db_session, seeded, ["music", "branding"], ProductionTaskStatus.COMPLETED)
    await _mark(db_session, seeded, ["render"], ProductionTaskStatus.RUNNING)
    render_id = seeded.rows["render"].id
    await _mark(db_session, seeded, ["render"], ProductionTaskStatus.COMPLETED)
    db_session.expunge_all()

    with capture_queries(db_session) as log:
        await scheduler.on_task_completed(db_session, render_id, success=True)

    production = await db_session.get(Production, seeded.production.id)
    assert production.status == ProductionStatus.COMPLETED
    assert production.completed_at is not None
    project = await db_session.get(Project, seeded.project.id)
    assert project.status == "ready"  # a clean render does not flip the project
    # load the render task, its (empty) downstream, the production, the
    # non-terminal count, the failed-task projection, and the production UPDATE.
    assert log.total == 8, log.summary()
