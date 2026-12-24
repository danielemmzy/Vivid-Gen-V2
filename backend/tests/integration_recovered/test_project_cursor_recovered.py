"""Owner/filter-bound project continuation with real two-session mutations."""
from datetime import UTC, datetime, timedelta

import pytest
from app.models.project import Project
from app.routers.projects import list_projects
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from .conftest import new_id

pytestmark = pytest.mark.integration


async def test_project_cursor_survives_ties_newer_insert_and_loaded_row_deletion(db_engine, as_system):
    owner, other = new_id("user"), new_id("user")
    ids = sorted([new_id("proj") for _ in range(6)], reverse=True)
    all_ids = list(ids)
    created_at = datetime(2026, 12, 1, tzinfo=UTC)
    factory = async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)
    try:
        async with factory() as session:
            await as_system(session)
            session.add_all([Project(
                id=project_id, user_id=owner, title="Launch project", status="ready", created_at=created_at,
            ) for project_id in ids])
            await session.commit()
            # A commit returns the connection to the pool, so the session-level
            # RLS context must be re-applied before the next read.
            await as_system(session)
            first = await list_projects(
                limit=2, offset=0, q="Launch", status=None, archived=False, user_id=owner, session=session,
            )
        assert [p["id"] for p in first["projects"]] == ids[:2]
        assert first["next_cursor"]

        async with factory() as session:
            await as_system(session)
            newer_id, foreign_id = new_id("proj"), new_id("proj")
            all_ids.extend([newer_id, foreign_id])
            session.add_all([
                Project(id=newer_id, user_id=owner, title="Launch new", status="ready", created_at=created_at + timedelta(seconds=1)),
                Project(id=foreign_id, user_id=other, title="Launch foreign", status="ready", created_at=created_at),
            ])
            await session.execute(delete(Project).where(Project.id == ids[0], Project.user_id == owner))
            await session.commit()

        async with factory() as session:
            await as_system(session)
            second = await list_projects(
                limit=2, offset=0, q="Launch", status=None, archived=False, cursor=first["next_cursor"], user_id=owner, session=session,
            )
            third = await list_projects(
                limit=2, offset=0, q="Launch", status=None, archived=False, cursor=second["next_cursor"], user_id=owner, session=session,
            )
        assert [p["id"] for p in second["projects"]] == ids[2:4]
        assert [p["id"] for p in third["projects"]] == ids[4:]
        assert third["has_more"] is False
        assert third["next_cursor"] is None
    finally:
        async with factory() as session:
            await as_system(session)
            await session.execute(delete(Project).where(Project.id.in_(all_ids), Project.user_id.in_([owner, other])))
            await session.commit()
