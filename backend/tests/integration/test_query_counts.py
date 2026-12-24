"""Query-count regression tests for the read paths every page depends on.

The rule these tests enforce is *stability*, not a magic number: the same
endpoint must issue the same number of SQL statements whether a user has 5 or
25 projects/shots/generations. A deliberate new query is fine and should be
explained in review; a count that grows with the row count is the N+1 defect
this audit exists to catch.

Runs against the migrated local PostgreSQL schema inside a rolled-back
transaction (same pattern as test_ownership_boundaries.py), so it skips cleanly
when PostgreSQL is unavailable and never leaves rows behind.
"""
from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import settings as app_settings
from app.models.generation import Generation
from app.models.project import Project, Shot
from app.routers.projects import get_project, list_projects
from app.services.generation.service import GenerationService
from tests.query_counter import capture_queries

from .conftest import new_id

pytestmark = pytest.mark.integration


def _user() -> str:
    return f"user_qc_{uuid4().hex[:20]}"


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
    except Exception as exc:  # noqa: BLE001 - missing local DB is a skip, not a failure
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


@pytest_asyncio.fixture
async def model_id(db_session):
    value = (
        await db_session.execute(text("SELECT id FROM core.ai_model LIMIT 1"))
    ).scalar_one_or_none()
    if value is None:
        pytest.skip("No AI model row is seeded in this database")
    return value


@pytest.fixture(autouse=True)
def _no_storage_calls(monkeypatch):
    """Query counts are about SQL; signing must not add boto3 work to a test."""
    monkeypatch.setattr(
        "app.services.storage.s3.presign_download",
        lambda key, expires=900: f"https://signed.example/{key}",
    )


async def _seed_projects(session: AsyncSession, user_id: str, count: int) -> list[Project]:
    projects = [
        Project(
            id=new_id("proj"),
            user_id=user_id,
            title=f"Project {index}",
            status="ready",
        )
        for index in range(count)
    ]
    session.add_all(projects)
    await session.flush()
    return projects


async def _seed_storyboard(
    session: AsyncSession,
    *,
    user_id: str,
    model_id: str,
    project: Project,
    shots: int,
) -> None:
    """One completed, owned generation per shot so preview mapping is exercised."""
    for index in range(shots):
        generation = Generation(
            id=new_id("gen"),
            user_id=user_id,
            type="text_to_video",
            status="completed",
            model_id=model_id,
            estimated_provider_cost_usd=0,
            output_s3_key=f"generations/{user_id}/{uuid4().hex}.mp4",
            thumbnail_s3_key=f"generations/{user_id}/{uuid4().hex}.jpg",
            duration_seconds=5,
        )
        session.add(generation)
        await session.flush()
        session.add(
            Shot(
                id=new_id("shot"),
                project_id=project.id,
                order_index=index,
                status="completed",
                prompt=f"Shot {index}",
                generation_id=generation.id,
                character_ids=[],
                generation_history=[],
            )
        )
    await session.flush()


@pytest.mark.asyncio
async def test_project_list_query_count_does_not_grow_with_project_count(
    db_session, model_id, as_user
):
    small_user, large_user = _user(), _user()
    await _seed_projects(db_session, small_user, 5)
    await _seed_projects(db_session, large_user, 25)

    # The library list is a user-scoped read: without the matching RLS owner
    # context every row is invisible and the page is empty for the wrong reason.
    await as_user(db_session, small_user)
    with capture_queries(db_session) as small_log:
        small = await list_projects(limit=50, offset=0, q=None, status=None, archived=False, user_id=small_user, session=db_session)
    await as_user(db_session, large_user)
    with capture_queries(db_session) as large_log:
        large = await list_projects(limit=50, offset=0, q=None, status=None, archived=False, user_id=large_user, session=db_session)

    assert len(small["projects"]) == 5
    assert len(large["projects"]) == 25
    # Stable count: the page is one query regardless of how many rows come back.
    assert small_log.total == large_log.total, (
        f"project list queries grew with row count:\n"
        f"5 projects:\n{small_log.summary()}\n25 projects:\n{large_log.summary()}"
    )


@pytest.mark.asyncio
async def test_project_detail_query_count_does_not_grow_with_shot_count(
    db_session, model_id
):
    small_user, large_user = _user(), _user()
    small_project = (await _seed_projects(db_session, small_user, 1))[0]
    large_project = (await _seed_projects(db_session, large_user, 1))[0]
    await _seed_storyboard(
        db_session,
        user_id=small_user,
        model_id=model_id,
        project=small_project,
        shots=5,
    )
    await _seed_storyboard(
        db_session,
        user_id=large_user,
        model_id=model_id,
        project=large_project,
        shots=25,
    )

    with capture_queries(db_session) as small_log:
        small = await get_project(small_project.id, user_id=small_user, session=db_session)
    with capture_queries(db_session) as large_log:
        large = await get_project(large_project.id, user_id=large_user, session=db_session)

    assert len(small["shots"]) == 5
    assert len(large["shots"]) == 25
    # Every shot reports its playable version â€” proving the batched preview
    # lookup still resolves after any change to the query strategy.
    assert all(shot["preview_url"] for shot in large["shots"])
    assert small_log.total == large_log.total, (
        f"project detail queries grew with shot count:\n"
        f"5 shots:\n{small_log.summary()}\n25 shots:\n{large_log.summary()}"
    )


@pytest.mark.asyncio
async def test_generation_list_query_count_does_not_grow_with_row_count(
    db_session, model_id
):
    small_user, large_user = _user(), _user()
    for user_id, count in ((small_user, 5), (large_user, 25)):
        db_session.add_all(
            [
                Generation(
                    id=new_id("gen"),
                    user_id=user_id,
                    type="text_to_image",
                    status="completed",
                    model_id=model_id,
                    estimated_provider_cost_usd=0,
                )
                for _ in range(count)
            ]
        )
        await db_session.flush()

    service = GenerationService(db_session)
    with capture_queries(db_session) as small_log:
        small_rows, small_more, _ = await service.list_for_user(small_user, limit=50)
    with capture_queries(db_session) as large_log:
        large_rows, large_more, _ = await service.list_for_user(large_user, limit=50)

    assert (len(small_rows), small_more) == (5, False)
    assert (len(large_rows), large_more) == (25, False)
    assert small_log.total == large_log.total, (
        f"generation list queries grew with row count:\n"
        f"5 rows:\n{small_log.summary()}\n25 rows:\n{large_log.summary()}"
    )


@pytest.mark.asyncio
async def test_generation_keyset_pages_are_stable_across_insert_and_delete(
    db_session, model_id, as_user,
):
    user_id = _user()
    await as_user(db_session, user_id)
    fixed_time = datetime(2026, 12, 1, tzinfo=UTC)
    rows = [
        Generation(
            id=f"gen_page_{index}", user_id=user_id, type="text_to_image",
            status="completed", model_id=model_id, estimated_provider_cost_usd=0,
            created_at=fixed_time,
        )
        for index in range(1, 6)
    ]
    db_session.add_all(rows)
    await db_session.flush()

    service = GenerationService(db_session)
    first_page, first_more, next_cursor = await service.list_for_user(user_id, limit=2)
    assert [item.id for item in first_page] == ["gen_page_5", "gen_page_4"]
    assert first_more is True
    assert next_cursor is not None

    # A newer insertion stays before this cursor and does not shift the next
    # page. Deleting an older unseen row simply removes that live result.
    db_session.add(Generation(
        id="gen_page_6", user_id=user_id, type="text_to_image",
        status="completed", model_id=model_id, estimated_provider_cost_usd=0,
        created_at=fixed_time,
    ))
    await db_session.delete(rows[2])
    await db_session.flush()

    second_page, second_more, final_cursor = await service.list_for_user(
        user_id, limit=2, cursor=next_cursor,
    )
    assert [item.id for item in second_page] == ["gen_page_2", "gen_page_1"]
    assert second_more is False
    assert final_cursor is None
