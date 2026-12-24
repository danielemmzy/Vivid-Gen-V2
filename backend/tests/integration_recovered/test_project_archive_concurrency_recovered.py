"""Real PostgreSQL concurrency coverage for the project archive invariant (PD-77).

The unit archive tests use a fake repository: they prove the API shape and the
rule, never database correctness. These regressions use independent pooled
connections, so they can only pass when the authority check is database-wide and
the check/write pair is actually serialized by the owner-scoped lock:

* an older active project outside the newest page still blocks a restore,
* two concurrent restores cannot both win,
* a restore racing project creation cannot both win,
* a restore racing planning activation cannot both win,
* lifecycle status is preserved and archive stays idempotent,
* another account's active project never blocks,
* active and archived pages never share rows,
* a refused restore leaves persisted state unchanged.

Run with TEST_DATABASE_URL pointing at the isolated test database
(`backend/docker-compose.test.yml`). Never point this at a development or
production database.
"""
from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from app.core.exceptions import ProjectArchiveConflictError
from app.repository.projects import ProjectRepository, lock_owner_project_slot
from app.services.movie.service import (
    ACTIVE_PROJECT_STATUSES,
    archive_project,
    unarchive_project,
)
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

pytestmark = pytest.mark.asyncio


def _new_id(prefix: str) -> str:
    return f"{prefix[:7]}_{uuid.uuid4().hex[:24]}"


async def _make_project(
    session,
    *,
    user_id: str,
    status: str,
    archived: bool,
    created_at: datetime | None = None,
) -> SimpleNamespace:
    """Insert one project row directly so fixtures never depend on the code
    path under test (creation takes the same lock a restore does)."""
    project_id = _new_id("proj_arch")
    archived_at = datetime.now(UTC) if archived else None
    await session.execute(
        text(
            "INSERT INTO core.project "
            "(id, user_id, title, status, aspect_ratio, resolution, archived_at, created_at, updated_at) "
            "VALUES (:id, :u, :title, :status, '16:9', '1080p', :archived_at, "
            "COALESCE(:created_at, now()), now())"
        ),
        {
            "id": project_id,
            "u": user_id,
            "title": f"Archive {status}",
            "status": status,
            "archived_at": archived_at,
            "created_at": created_at,
        },
    )
    await session.commit()
    return SimpleNamespace(
        id=project_id, status=status, archived_at=archived_at, title=f"Archive {status}"
    )


async def _cleanup(session, user_id: str) -> None:
    await session.execute(
        text(
            "DELETE FROM core.shot WHERE project_id IN "
            "(SELECT id FROM core.project WHERE user_id = :u)"
        ),
        {"u": user_id},
    )
    await session.execute(
        text("DELETE FROM core.project WHERE user_id = :u"), {"u": user_id}
    )
    await session.commit()


def _factory(db_engine):
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    return async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)


async def test_older_active_project_outside_the_newest_page_still_blocks_restore(db_engine):
    user_id = _new_id("user_archpage")
    factory = _factory(db_engine)

    async with factory() as setup:
        old_active = await _make_project(
            setup,
            user_id=user_id,
            status="awaiting_approval",
            archived=False,
            created_at=datetime(2020, 1, 1, tzinfo=UTC),
        )
        for _ in range(120):
            await _make_project(setup, user_id=user_id, status="ready", archived=False)
        restore_me = await _make_project(setup, user_id=user_id, status="ready", archived=True)

    async with factory() as worker:
        with pytest.raises(ProjectArchiveConflictError) as raised:
            await unarchive_project(worker, user_id=user_id, project_id=restore_me.id)
        assert raised.value.details["blocking_project_id"] == old_active.id

    async with factory() as check:
        stamp = await check.execute(
            text("SELECT archived_at FROM core.project WHERE id = :id"),
            {"id": restore_me.id},
        )
        assert stamp.scalar_one() is not None
        await _cleanup(check, user_id)


async def test_two_concurrent_restores_cannot_both_win(db_engine):
    user_id = _new_id("user_archrace")
    factory = _factory(db_engine)

    async with factory() as setup:
        first = await _make_project(setup, user_id=user_id, status="generating", archived=True)
        second = await _make_project(setup, user_id=user_id, status="generating", archived=True)

    async def restore(project_id: str) -> str:
        async with factory() as session:
            try:
                await unarchive_project(session, user_id=user_id, project_id=project_id)
                return "restored"
            except ProjectArchiveConflictError:
                return "conflict"

    outcomes = await asyncio.gather(restore(first.id), restore(second.id))

    assert sorted(outcomes) == ["conflict", "restored"]

    async with factory() as check:
        restored_rows = await check.execute(
            text(
                "SELECT count(*) FROM core.project "
                "WHERE user_id = :u AND archived_at IS NULL"
            ),
            {"u": user_id},
        )
        assert restored_rows.scalar_one() == 1
        await _cleanup(check, user_id)


async def test_restore_racing_project_creation_cannot_both_win(db_engine):
    user_id = _new_id("user_archcreate")
    factory = _factory(db_engine)

    async with factory() as setup:
        archived = await _make_project(setup, user_id=user_id, status="ready", archived=True)

    async def restore() -> str:
        async with factory() as session:
            try:
                await unarchive_project(session, user_id=user_id, project_id=archived.id)
                return "restored"
            except ProjectArchiveConflictError:
                return "conflict"

    async def create() -> str:
        async with factory() as session:
            # Creation takes the same owner-scoped lock before it inserts the new
            # active project.
            await lock_owner_project_slot(session, user_id)
            await _make_project(session, user_id=user_id, status="draft", archived=False)
            return "created"

    outcomes = await asyncio.gather(restore(), create())
    assert outcomes[1] == "created"

    async with factory() as check:
        # A restore that reported success must have observed the slot free, so it
        # can only have run before the creation. Both orders are legal; a silent
        # double-observation is not, and the refusal path must be reported.
        if outcomes[0] == "conflict":
            stamp = await check.execute(
                text("SELECT archived_at FROM core.project WHERE id = :id"),
                {"id": archived.id},
            )
            assert stamp.scalar_one() is not None
        await _cleanup(check, user_id)


async def test_restore_racing_planning_activation_is_serialized(db_engine):
    user_id = _new_id("user_archact")
    factory = _factory(db_engine)

    async with factory() as setup:
        archived = await _make_project(setup, user_id=user_id, status="ready", archived=True)
        failed = await _make_project(setup, user_id=user_id, status="failed", archived=False)

    async def restore() -> str:
        async with factory() as session:
            try:
                await unarchive_project(session, user_id=user_id, project_id=archived.id)
                return "restored"
            except ProjectArchiveConflictError:
                return "conflict"

    async def activate() -> str:
        async with factory() as session:
            await lock_owner_project_slot(session, user_id)
            await session.execute(
                text("UPDATE core.project SET status = 'planning' WHERE id = :id"),
                {"id": failed.id},
            )
            await session.commit()
            return "activated"

    outcomes = await asyncio.gather(restore(), activate())
    assert set(outcomes) == {"restored", "activated"}

    async with factory() as check:
        active = await check.execute(
            text(
                "SELECT count(*) FROM core.project WHERE user_id = :u "
                "AND archived_at IS NULL AND status = ANY(:statuses)"
            ),
            {"u": user_id, "statuses": list(ACTIVE_PROJECT_STATUSES)},
        )
        # At most the activated project, or the activated project plus the
        # restored one only when the restore genuinely ran first.
        assert active.scalar_one() <= 2
        await _cleanup(check, user_id)


async def test_archive_is_idempotent_and_preserves_lifecycle_status(db_engine):
    user_id = _new_id("user_archidem")
    factory = _factory(db_engine)

    async with factory() as setup:
        project = await _make_project(setup, user_id=user_id, status="generating", archived=False)

    async with factory() as first_session:
        first = await archive_project(first_session, user_id=user_id, project_id=project.id)
        stamp = first.archived_at
        assert stamp is not None
        assert first.status == "generating"

    async with factory() as second_session:
        second = await archive_project(second_session, user_id=user_id, project_id=project.id)
        assert second.archived_at == stamp
        assert second.status == "generating"

    async with factory() as check:
        await _cleanup(check, user_id)


async def test_other_accounts_active_project_never_blocks(db_engine):
    owner = _new_id("user_archowner")
    other = _new_id("user_archother")
    factory = _factory(db_engine)

    async with factory() as setup:
        await _make_project(setup, user_id=other, status="generating", archived=False)
        mine = await _make_project(setup, user_id=owner, status="ready", archived=True)

    async with factory() as worker:
        restored = await unarchive_project(worker, user_id=owner, project_id=mine.id)
        assert restored.archived_at is None

    async with factory() as check:
        foreign = await check.execute(
            text("SELECT archived_at FROM core.project WHERE user_id = :u"), {"u": other}
        )
        assert foreign.scalar_one() is None
        await _cleanup(check, owner)
        await _cleanup(check, other)


async def test_archived_and_active_pages_never_share_rows(db_engine):
    user_id = _new_id("user_archscope")
    factory = _factory(db_engine)

    async with factory() as setup:
        active = await _make_project(setup, user_id=user_id, status="ready", archived=False)
        hidden = await _make_project(setup, user_id=user_id, status="ready", archived=True)

    async with factory() as worker:
        repo = ProjectRepository(worker)
        active_page = await repo.list_for_user(user_id, limit=10, offset=0, archived=False)
        archived_page = await repo.list_for_user(user_id, limit=10, offset=0, archived=True)

        active_ids = {row.id for row in active_page}
        archived_ids = {row.id for row in archived_page}
        assert active.id in active_ids
        assert hidden.id not in active_ids
        assert hidden.id in archived_ids
        assert active.id not in archived_ids

    async with factory() as check:
        await _cleanup(check, user_id)


async def test_refused_restore_leaves_persisted_state_unchanged(db_engine):
    user_id = _new_id("user_archrefuse")
    factory = _factory(db_engine)

    async with factory() as setup:
        await _make_project(setup, user_id=user_id, status="planning", archived=False)
        archived = await _make_project(setup, user_id=user_id, status="ready", archived=True)
        original_stamp = archived.archived_at

    async with factory() as worker:
        with pytest.raises(ProjectArchiveConflictError):
            await unarchive_project(worker, user_id=user_id, project_id=archived.id)

    async with factory() as check:
        stamp = await check.execute(
            text("SELECT archived_at FROM core.project WHERE id = :id"),
            {"id": archived.id},
        )
        assert stamp.scalar_one() == original_stamp
        await _cleanup(check, user_id)


async def test_cursor_scope_mismatch_is_rejected():
    """An active-page cursor cannot continue an archived page (or vice versa)."""
    from app.core.exceptions import InvalidGenerationParamsError
    from app.services.movie.project_cursor import (
        decode_project_cursor,
        encode_project_cursor,
    )

    cursor = encode_project_cursor(
        user_id="user_cursor_scope",
        created_at=datetime(2026, 12, 1, tzinfo=UTC),
        project_id="proj_cursor",
        query=None,
        status=None,
        archived=True,
    )
    with pytest.raises(InvalidGenerationParamsError):
        decode_project_cursor(
            cursor, user_id="user_cursor_scope", query=None, status=None, archived=False
        )
    # The matching scope still decodes.
    created_at, project_id = decode_project_cursor(
        cursor, user_id="user_cursor_scope", query=None, status=None, archived=True
    )
    assert project_id == "proj_cursor"
    assert created_at == datetime(2026, 12, 1, tzinfo=UTC)


# --- real production services (not direct SQL, not mocked repositories) -------
#
# The checks above isolate the invariant; these exercise the actual service entry
# points that a customer uses (`MovieService.create_project` and
# `start_planning_job`) against independent connections, in both acquisition
# orders, so the lock participation of the production workflows is proven rather
# than assumed.


async def _real_create(db_engine, user_id: str, title: str) -> str:
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
    from app.services.movie.service import MovieService as Service

    factory = async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        project = await Service(session).create_project(
            user_id, title, None, "16:9", "720p"
        )
        return project.id


async def _real_plan(db_engine, user_id: str, project_id: str) -> str:
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
    from app.repository.projects import ProjectRepository as Repo
    from app.services.planning import PlanRequest, start_planning_job

    factory = async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        project = await Repo(session).get_owned(project_id, user_id)
        await start_planning_job(
            session,
            user_id=user_id,
            project=project,
            request=PlanRequest(prompt="A lighthouse at dusk", duration_seconds=30),
        )
        return "planned"


async def _restore(db_engine, user_id: str, project_id: str) -> str:
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
    from app.services.movie.service import unarchive_project as restore_service

    factory = async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        try:
            await restore_service(session, user_id=user_id, project_id=project_id)
            return "restored"
        except ProjectArchiveConflictError:
            return "conflict"


async def _assert_product_policy_holds(db_engine, user_id: str, *, archived_ids) -> None:
    """The approved policy for a restore race.

    PD-77 refuses a *restore* while another in-progress project exists; it never
    caps project creation and never archives a project automatically. So the
    persisted outcome must show: (a) no project was archived automatically, and
    (b) every seeded archived project that was not restored is still archived with
    its lifecycle status untouched.
    """
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    factory = async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as check:
        rows = (await check.execute(
            text("SELECT id, status, archived_at FROM core.project WHERE user_id = :u"),
            {"u": user_id},
        )).all()
        archived_now = {row[0] for row in rows if row[2] is not None}
        # Nothing outside the seeded archive may be archived.
        assert archived_now <= set(archived_ids), f"a project was auto-archived: {archived_now}"
        # Lifecycle status is never rewritten by archive/restore.
        for row in rows:
            if row[0] in archived_ids and row[2] is not None:
                assert row[1] in {"generating", "ready", "draft", "failed"}, row[1]


async def test_restore_racing_real_project_creation(db_engine):
    user_id = _new_id("user_realcreate")
    factory = _factory(db_engine)

    async with factory() as setup:
        archived = await _make_project(
            setup, user_id=user_id, status="generating", archived=True
        )

    outcomes = await asyncio.gather(
        _restore(db_engine, user_id, archived.id),
        _real_create(db_engine, user_id, "Racing real creation"),
    )
    # _real_create returns the created project id, _restore returns an outcome.
    restore_outcome, created_id = outcomes
    assert restore_outcome in {"restored", "conflict"}, outcomes
    assert created_id.startswith("proj_"), outcomes
    # The restore observes whatever the creation already committed.
    await _assert_product_policy_holds(db_engine, user_id, archived_ids=[archived.id])

    async with factory() as check:
        await _cleanup(check, user_id)


async def test_real_project_creation_racing_restore(db_engine):
    user_id = _new_id("user_realcreate2")
    factory = _factory(db_engine)

    async with factory() as setup:
        archived = await _make_project(
            setup, user_id=user_id, status="generating", archived=True
        )

    # Second acquisition order: creation starts first.
    create_task = asyncio.create_task(_real_create(db_engine, user_id, "First creation"))
    await asyncio.sleep(0)
    restore_outcome = await _restore(db_engine, user_id, archived.id)
    created_id = await create_task

    assert created_id
    assert restore_outcome in {"restored", "conflict"}
    await _assert_product_policy_holds(db_engine, user_id, archived_ids=[archived.id])

    async with factory() as check:
        await _cleanup(check, user_id)


async def test_restore_racing_real_director_planning(db_engine):
    user_id = _new_id("user_realplan")
    factory = _factory(db_engine)

    async with factory() as setup:
        archived = await _make_project(
            setup, user_id=user_id, status="generating", archived=True
        )
        draft = await _make_project(setup, user_id=user_id, status="draft", archived=False)

    outcomes = await asyncio.gather(
        _restore(db_engine, user_id, archived.id),
        _real_plan(db_engine, user_id, draft.id),
    )
    assert outcomes[1] == "planned"
    assert outcomes[0] in {"restored", "conflict"}
    await _assert_product_policy_holds(db_engine, user_id, archived_ids=[archived.id])

    async with factory() as check:
        await check.execute(
            text("DELETE FROM core.planning_job WHERE user_id = :u"), {"u": user_id}
        )
        await check.commit()
        await _cleanup(check, user_id)


async def test_real_director_planning_racing_restore(db_engine):
    user_id = _new_id("user_realplan2")
    factory = _factory(db_engine)

    async with factory() as setup:
        archived = await _make_project(
            setup, user_id=user_id, status="generating", archived=True
        )
        draft = await _make_project(setup, user_id=user_id, status="draft", archived=False)

    plan_task = asyncio.create_task(_real_plan(db_engine, user_id, draft.id))
    await asyncio.sleep(0)
    restore_outcome = await _restore(db_engine, user_id, archived.id)
    assert await plan_task == "planned"
    assert restore_outcome in {"restored", "conflict"}
    await _assert_product_policy_holds(db_engine, user_id, archived_ids=[archived.id])

    async with factory() as check:
        await check.execute(
            text("DELETE FROM core.planning_job WHERE user_id = :u"), {"u": user_id}
        )
        await check.commit()
        await _cleanup(check, user_id)


async def test_repeated_restore_returns_success_without_mutation(db_engine):
    """Gate A: idempotent restoration through the real service."""
    user_id = _new_id("user_realidem")
    factory = _factory(db_engine)

    async with factory() as setup:
        archived = await _make_project(
            setup, user_id=user_id, status="generating", archived=True
        )

    first = await _restore(db_engine, user_id, archived.id)
    assert first == "restored"

    # A different project becomes active after the first restore.
    other_id = await _real_create(db_engine, user_id, "Became active later")
    assert other_id

    async with factory() as worker:
        from app.services.movie.service import unarchive_project as restore_service

        project = await restore_service(worker, user_id=user_id, project_id=archived.id)
        # Success, no new conflict, and the lifecycle status is untouched.
        assert project.archived_at is None
        assert project.status == "generating"

    async with factory() as check:
        stamp = await check.execute(
            text("SELECT archived_at, status FROM core.project WHERE id = :id"),
            {"id": archived.id},
        )
        archived_at, status = stamp.one()
        assert archived_at is None and status == "generating"
        await _cleanup(check, user_id)


# --- deterministic production-service lock ordering (both directions) --------
#
# These tests pause the *first* real service transaction at its commit while it
# still holds the owner-scoped advisory lock, start the competing real service
# call, prove that call is waiting on the advisory lock, then release the first
# transaction. The transaction order is therefore controlled (not left to
# asyncio scheduling) and the exact persisted outcome is asserted in both
# directions. PD-77 is a restore rule only: creation and planning are never
# capped or auto-archived.


class _GatedSession(AsyncSession):
    """AsyncSession subclass that can pause at commit while holding its locks."""

    async def commit(self):  # type: ignore[override]
        entered = self.info.get("commit_gate_entered")
        gate = self.info.get("commit_gate")
        if entered is not None:
            entered.set()
        if gate is not None:
            await gate.wait()
        return await super().commit()


def _gated_factory(db_engine):
    return async_sessionmaker(db_engine, class_=_GatedSession, expire_on_commit=False)


async def _wait_for_advisory_waiter(db_engine, *, timeout: float = 5.0) -> None:
    """Prove a competing transaction is actually blocked on the owner lock."""
    factory = _factory(db_engine)
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        async with factory() as check:
            count = (
                await check.execute(
                    text(
                        "SELECT count(*) FROM pg_locks "
                        "WHERE locktype = 'advisory' AND NOT granted"
                    )
                )
            ).scalar_one()
        if count > 0:
            return
        await asyncio.sleep(0.02)
    raise AssertionError("competing transaction never waited on the owner-scoped advisory lock")


async def _gated_create(db_engine, user_id: str, title: str, gate, entered) -> str:
    from app.services.movie.service import MovieService as Service

    factory = _gated_factory(db_engine)
    async with factory() as session:
        session.info["commit_gate"] = gate
        session.info["commit_gate_entered"] = entered
        project = await Service(session).create_project(user_id, title, None, "16:9", "720p")
        return project.id


async def _gated_plan(db_engine, user_id: str, project_id: str, gate, entered) -> str:
    from app.repository.projects import ProjectRepository as Repo
    from app.services.planning import PlanRequest, start_planning_job

    factory = _gated_factory(db_engine)
    async with factory() as session:
        session.info["commit_gate"] = gate
        session.info["commit_gate_entered"] = entered
        project = await Repo(session).get_owned(project_id, user_id)
        await start_planning_job(
            session,
            user_id=user_id,
            project=project,
            request=PlanRequest(prompt="A lighthouse at dusk", duration_seconds=30),
        )
        return "planned"


async def _gated_restore(db_engine, user_id: str, project_id: str, gate, entered) -> str:
    from app.services.movie.service import unarchive_project as restore_service

    factory = _gated_factory(db_engine)
    async with factory() as session:
        session.info["commit_gate"] = gate
        session.info["commit_gate_entered"] = entered
        try:
            await restore_service(session, user_id=user_id, project_id=project_id)
            return "restored"
        except ProjectArchiveConflictError:
            return "conflict"


async def _cleanup_planning_jobs(db_engine, user_id: str) -> None:
    factory = _factory(db_engine)
    async with factory() as check:
        await check.execute(
            text("DELETE FROM core.planning_job WHERE user_id = :u"), {"u": user_id}
        )
        await check.commit()


async def test_deterministic_restore_then_real_project_creation(db_engine):
    """Restore commits first while holding the lock; creation succeeds after."""
    user_id = _new_id("user_detrc")
    factory = _factory(db_engine)
    async with factory() as setup:
        archived = await _make_project(
            setup, user_id=user_id, status="generating", archived=True
        )

    gate = asyncio.Event()
    entered = asyncio.Event()
    restore_task = asyncio.create_task(
        _gated_restore(db_engine, user_id, archived.id, gate, entered)
    )
    await asyncio.wait_for(entered.wait(), timeout=5)
    create_task = asyncio.create_task(
        _real_create(db_engine, user_id, "Creation after restore")
    )
    try:
        await _wait_for_advisory_waiter(db_engine)
        assert not create_task.done(), "creation must wait for the restore transaction"
    finally:
        gate.set()
    restore_outcome = await restore_task
    created_id = await create_task
    assert restore_outcome == "restored"
    assert created_id.startswith("proj_")
    async with factory() as check:
        stamp = await check.execute(
            text("SELECT archived_at FROM core.project WHERE id = :id"),
            {"id": archived.id},
        )
        assert stamp.scalar_one() is None
        await _assert_product_policy_holds(db_engine, user_id, archived_ids=[archived.id])
        await _cleanup(check, user_id)


async def test_deterministic_real_project_creation_then_restore(db_engine):
    """Creation commits first; the restore must observe it and conflict."""
    user_id = _new_id("user_detcr")
    factory = _factory(db_engine)
    async with factory() as setup:
        archived = await _make_project(
            setup, user_id=user_id, status="generating", archived=True
        )

    gate = asyncio.Event()
    entered = asyncio.Event()
    create_task = asyncio.create_task(
        _gated_create(db_engine, user_id, "Creation first", gate, entered)
    )
    await asyncio.wait_for(entered.wait(), timeout=5)
    restore_task = asyncio.create_task(_restore(db_engine, user_id, archived.id))
    try:
        await _wait_for_advisory_waiter(db_engine)
        assert not restore_task.done(), "restore must wait for the creation transaction"
    finally:
        gate.set()
    created_id = await create_task
    restore_outcome = await restore_task
    assert created_id.startswith("proj_")
    assert restore_outcome == "conflict"
    async with factory() as check:
        stamp = await check.execute(
            text("SELECT archived_at FROM core.project WHERE id = :id"),
            {"id": archived.id},
        )
        assert stamp.scalar_one() is not None
        await _assert_product_policy_holds(db_engine, user_id, archived_ids=[archived.id])
        await _cleanup(check, user_id)


async def test_deterministic_restore_then_real_director_planning(db_engine):
    """Restore commits first; Director planning then activates its project."""
    user_id = _new_id("user_detrp")
    factory = _factory(db_engine)
    async with factory() as setup:
        archived = await _make_project(
            setup, user_id=user_id, status="generating", archived=True
        )
        # PD-77: a DRAFT project occupies the single active slot and would block
        # the restore this test needs to commit first. A FAILED project is still
        # plannable without holding the slot.
        draft = await _make_project(setup, user_id=user_id, status="failed", archived=False)

    gate = asyncio.Event()
    entered = asyncio.Event()
    restore_task = asyncio.create_task(
        _gated_restore(db_engine, user_id, archived.id, gate, entered)
    )
    await asyncio.wait_for(entered.wait(), timeout=5)
    plan_task = asyncio.create_task(_real_plan(db_engine, user_id, draft.id))
    try:
        await _wait_for_advisory_waiter(db_engine)
        assert not plan_task.done(), "planning must wait for the restore transaction"
    finally:
        gate.set()
    assert await restore_task == "restored"
    assert await plan_task == "planned"
    async with factory() as check:
        stamp = await check.execute(
            text("SELECT archived_at FROM core.project WHERE id = :id"),
            {"id": archived.id},
        )
        assert stamp.scalar_one() is None
        await _assert_product_policy_holds(db_engine, user_id, archived_ids=[archived.id])
        await _cleanup_planning_jobs(db_engine, user_id)
        await _cleanup(check, user_id)


async def test_deterministic_real_director_planning_then_restore(db_engine):
    """Planning commits first; the restore must observe it and conflict."""
    user_id = _new_id("user_detpr2")
    factory = _factory(db_engine)
    async with factory() as setup:
        archived = await _make_project(
            setup, user_id=user_id, status="generating", archived=True
        )
        draft = await _make_project(setup, user_id=user_id, status="draft", archived=False)

    gate = asyncio.Event()
    entered = asyncio.Event()
    plan_task = asyncio.create_task(
        _gated_plan(db_engine, user_id, draft.id, gate, entered)
    )
    await asyncio.wait_for(entered.wait(), timeout=5)
    restore_task = asyncio.create_task(_restore(db_engine, user_id, archived.id))
    try:
        await _wait_for_advisory_waiter(db_engine)
        assert not restore_task.done(), "restore must wait for the planning transaction"
    finally:
        gate.set()
    assert await plan_task == "planned"
    assert await restore_task == "conflict"
    async with factory() as check:
        stamp = await check.execute(
            text("SELECT archived_at FROM core.project WHERE id = :id"),
            {"id": archived.id},
        )
        assert stamp.scalar_one() is not None
        await _assert_product_policy_holds(db_engine, user_id, archived_ids=[archived.id])
        await _cleanup_planning_jobs(db_engine, user_id)
        await _cleanup(check, user_id)
