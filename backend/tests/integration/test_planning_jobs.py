"""DB-backed lifecycle of a background planning job.

Runs against the migrated local PostgreSQL (`tests/integration/conftest.py`
wraps each test in a transaction that is rolled back), and skips cleanly when
no database is reachable. Nothing here calls a model: `run_plan` is replaced,
so the test measures the job's state machine, idempotency and failure
reporting — not provider latency.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
import pytest_asyncio
from fastapi import HTTPException
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import settings as app_settings
from app.core.constants import PlanningJobStatus, ProjectStatus
from app.core.exceptions import IdempotencyConflictError, PlanValidationError
from app.jobs import planning as planning_job_module
from app.models.planning_job import PlanningJob
from app.models.project import Project
from app.routers.projects import retry_plan_job
from app.services import planning as planning_service
from app.services.planning import PlanRequest, load_planning_job, start_planning_job

pytestmark = pytest.mark.integration

USER_ID = "user_planning_test"


@pytest_asyncio.fixture(scope="module")
async def db_engine():
    """Own NullPool engine, bound to this module's event loop.

    The app's shared engine pools connections, and pytest-asyncio runs a fresh
    loop per test on Windows — a pooled asyncpg connection then belongs to a
    closed loop ("Event loop is closed"). NullPool also means each connection
    must opt into system context explicitly, which is what `as_user` does for
    the isolation path.
    """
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
    """One outer transaction per test; the service's own `commit()` calls
    become savepoint releases, so the rollback below leaves the database
    exactly as it was."""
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


@pytest.fixture
def as_user():
    async def _as_user(session: AsyncSession, user_id: str) -> None:
        await session.execute(
            text("SELECT set_config('app.current_user_id', :uid, false)"), {"uid": user_id}
        )
        await session.execute(text("SELECT set_config('app.is_system_context', 'false', false)"))

    return _as_user


@pytest_asyncio.fixture
async def project(db_session, as_user):
    await as_user(db_session, USER_ID)
    row = Project(
        id="proj_planning_test",
        user_id=USER_ID,
        title="Planning lifecycle",
        status=ProjectStatus.DRAFT,
        aspect_ratio="16:9",
        resolution="720p",
    )
    db_session.add(row)
    await db_session.commit()
    return row


@pytest.fixture
def enqueued(monkeypatch):
    calls: list[str] = []

    async def fake_enqueue(job_id: str) -> None:
        calls.append(job_id)

    monkeypatch.setattr("app.jobs.queue.enqueue_planning_job", fake_enqueue)
    return calls


def _request() -> PlanRequest:
    return PlanRequest(prompt="A calm product video for a wellness brand", duration_seconds=15)


async def test_starting_twice_reuses_the_job_in_flight(db_session, project, enqueued):
    first, created_first = await start_planning_job(
        db_session, user_id=USER_ID, project=project, request=_request()
    )
    second, created_second = await start_planning_job(
        db_session, user_id=USER_ID, project=project, request=_request()
    )

    assert created_first is True
    assert created_second is False
    # The double-click guarantee: one row, one Director call.
    assert first.id == second.id
    assert enqueued == [first.id]
    assert project.status == ProjectStatus.PLANNING


async def test_changed_brief_conflicts_with_active_job_without_enqueuing_another(
    db_session, project, enqueued
):
    first, created = await start_planning_job(
        db_session, user_id=USER_ID, project=project, request=_request()
    )
    assert created is True

    changed = PlanRequest(
        prompt="A different wellness brand video", duration_seconds=15
    )
    with pytest.raises(IdempotencyConflictError):
        await start_planning_job(
            db_session, user_id=USER_ID, project=project, request=changed
        )

    active = await planning_service.active_planning_job(db_session, project.id)
    assert active is not None
    assert active.id == first.id
    assert active.request_json == _request().model_dump(mode="json")
    assert enqueued == [first.id]


async def test_a_stale_job_is_reported_failed_instead_of_polling_forever(
    db_session, project, enqueued
):
    job, _ = await start_planning_job(
        db_session, user_id=USER_ID, project=project, request=_request()
    )
    job.status = PlanningJobStatus.RUNNING
    job.updated_at = datetime.now(timezone.utc) - timedelta(
        seconds=planning_service.settings.planning_job_stale_seconds + 30
    )
    await db_session.commit()

    loaded = await load_planning_job(db_session, project_id=project.id, job_id=job.id)

    assert loaded.status == PlanningJobStatus.FAILED
    assert loaded.error_code == "PLANNING_STALE"


async def test_a_new_job_can_start_once_the_stale_one_is_reaped(db_session, project, enqueued):
    stale, _ = await start_planning_job(
        db_session, user_id=USER_ID, project=project, request=_request()
    )
    stale.updated_at = datetime.now(timezone.utc) - timedelta(
        seconds=planning_service.settings.planning_job_stale_seconds + 30
    )
    await db_session.commit()

    fresh, created = await start_planning_job(
        db_session, user_id=USER_ID, project=project, request=_request()
    )

    assert created is True
    assert fresh.id != stale.id
    # The second start queued exactly one new job; the dead one was reaped.
    assert enqueued == [stale.id, fresh.id]


async def test_success_records_the_production_and_replays_idempotently(
    db_session, project, enqueued, monkeypatch
):
    job, _ = await start_planning_job(
        db_session, user_id=USER_ID, project=project, request=_request()
    )

    calls: list[str] = []

    class FakeProduction:
        id = "prod_from_job"

    async def fake_run_plan(session, *, user_id, project, request):
        calls.append(project.id)
        return FakeProduction()

    monkeypatch.setattr(planning_job_module, "run_plan", fake_run_plan)

    await planning_job_module._run_planning_job(db_session, job.id)
    await db_session.refresh(job)

    assert job.status == PlanningJobStatus.SUCCEEDED
    assert job.production_id == "prod_from_job"
    assert job.attempts == 1

    # A worker that re-runs an already-succeeded job must not plan again.
    await planning_job_module._run_planning_job(db_session, job.id)
    assert calls == [project.id]


async def test_model_failure_is_recorded_with_reasons_and_rolls_the_project_back(
    db_session, project, enqueued, monkeypatch
):
    job, _ = await start_planning_job(
        db_session, user_id=USER_ID, project=project, request=_request()
    )

    async def fake_run_plan(session, *, user_id, project, request):
        raise PlanValidationError(
            "This plan cannot be approved as-is",
            details={"errors": ["Scene 2 has no executable visual"]},
        )

    monkeypatch.setattr(planning_job_module, "run_plan", fake_run_plan)

    await planning_job_module._run_planning_job(db_session, job.id)
    await db_session.refresh(job)
    await db_session.refresh(project)

    assert job.status == PlanningJobStatus.FAILED
    assert job.error_code == "PLAN_VALIDATION_FAILED"
    assert job.error_details == {"errors": ["Scene 2 has no executable visual"]}
    # The screen must be able to leave "planning" and stop polling.
    assert project.status == ProjectStatus.FAILED
    assert project.error_message == "This plan cannot be approved as-is"


async def test_attempts_are_bounded(db_session, project, enqueued, monkeypatch):
    job, _ = await start_planning_job(
        db_session, user_id=USER_ID, project=project, request=_request()
    )
    monkeypatch.setattr(
        planning_job_module.settings,
        "planning_job_max_attempts",
        1,
    )
    job.attempts = 1
    await db_session.commit()

    called = False

    async def fake_run_plan(*args, **kwargs):
        nonlocal called
        called = True

    monkeypatch.setattr(planning_job_module, "run_plan", fake_run_plan)

    await planning_job_module._run_planning_job(db_session, job.id)
    await db_session.refresh(job)

    assert job.status == PlanningJobStatus.FAILED
    assert job.error_code == "PLANNING_RETRY_EXHAUSTED"
    # Bounded retries mean the model is never called a third time.
    assert called is False


async def test_only_one_job_row_exists_per_start(db_session, project, enqueued):
    await start_planning_job(db_session, user_id=USER_ID, project=project, request=_request())
    await start_planning_job(db_session, user_id=USER_ID, project=project, request=_request())

    rows = (
        await db_session.execute(
            select(PlanningJob).where(PlanningJob.project_id == project.id)
        )
    ).scalars().all()

    assert len(rows) == 1


async def test_the_database_itself_rejects_a_second_active_job(db_session, project, enqueued):
    """The read-then-insert in `start_planning_job` cannot be atomic by itself.

    Two simultaneous submits can both see "nothing active"; migration 0016's
    partial unique index is what makes the idempotency guarantee real, so this
    asserts the constraint instead of trusting the service check.
    """
    await start_planning_job(db_session, user_id=USER_ID, project=project, request=_request())

    db_session.add(
        PlanningJob(
            id="pjob_racing",
            project_id=project.id,
            user_id=USER_ID,
            status=PlanningJobStatus.QUEUED,
            request_json=_request().model_dump(mode="json"),
            attempts=0,
        )
    )
    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()


async def test_a_finished_job_does_not_block_the_next_one(db_session, project, enqueued):
    first, _ = await start_planning_job(
        db_session, user_id=USER_ID, project=project, request=_request()
    )
    first.status = PlanningJobStatus.SUCCEEDED
    first.production_id = "prod_first"
    await db_session.commit()

    second, created = await start_planning_job(
        db_session, user_id=USER_ID, project=project, request=_request()
    )

    assert created is True
    assert second.id != first.id
    # History stays: the succeeded row is still there for support/debugging.
    assert enqueued == [first.id, second.id]


async def test_retry_queues_a_new_job_from_the_stored_request(
    db_session, project, enqueued
):
    """The retry endpoint is called directly: FastAPI's dependencies are only
    applied by the router, so passing `user_id`/`session` here exercises the
    same code path without a second HTTP harness."""
    failed, _ = await start_planning_job(
        db_session, user_id=USER_ID, project=project, request=_request()
    )
    failed.status = PlanningJobStatus.FAILED
    failed.error_code = "PLANNER_FAILED"
    failed.error_message = "AI Director request failed"
    failed.finished_at = datetime.now(timezone.utc)
    project.status = ProjectStatus.FAILED
    await db_session.commit()

    payload = await retry_plan_job(project.id, failed.id, user_id=USER_ID, session=db_session)

    assert payload["id"] != failed.id
    assert payload["status"] == PlanningJobStatus.QUEUED
    assert payload["idempotent"] is False
    retried = await db_session.get(PlanningJob, payload["id"])
    # The user's original brief is replayed from the row, not from new input.
    assert retried.request_json["prompt"] == _request().prompt
    assert enqueued == [failed.id, payload["id"]]


async def test_retry_refuses_a_job_that_did_not_fail(db_session, project, enqueued):
    job, _ = await start_planning_job(
        db_session, user_id=USER_ID, project=project, request=_request()
    )

    with pytest.raises(HTTPException) as excinfo:
        await retry_plan_job(project.id, job.id, user_id=USER_ID, session=db_session)

    assert excinfo.value.status_code == 409
    # A 409 must not queue anything or reset the job that is still working.
    assert enqueued == [job.id]
    await db_session.refresh(job)
    assert job.status == PlanningJobStatus.QUEUED
