from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.dependencies import current_user_id, db_session, require_verified_email
from app.main import app
from app.models.stored_file import StoredFile

pytestmark = pytest.mark.integration


@pytest.mark.asyncio
async def test_stored_file_cursor_keeps_tied_pages_stable_across_insert_and_delete(
    db_engine, as_system
):
    factory = async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)
    run_id = uuid4().hex
    user_id = f"file_cursor_{run_id}"
    created_at = datetime(2026, 12, 10, tzinfo=UTC)
    initial_ids = [f"sf_{run_id}_{suffix}" for suffix in "abcd"]

    async with factory() as seed:
        await as_system(seed)
        seed.add_all(
            StoredFile(
                id=file_id,
                user_id=user_id,
                project_id=None,
                storage_key=f"generations/{user_id}/{file_id}.mp4",
                category="generated",
                source_record_type="generation",
                content_type="video/mp4",
                status="available",
                created_at=created_at,
            )
            for file_id in initial_ids
        )
        await seed.commit()

    async def test_user():
        return user_id

    async def verified():
        return None

    async def test_session():
        async with factory() as session:
            await as_system(session)
            yield session

    app.dependency_overrides[current_user_id] = test_user
    app.dependency_overrides[db_session] = test_session
    app.dependency_overrides[require_verified_email] = verified
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            first = await client.get(
                "/api/v1/uploads/files?limit=2&category=generated&q=video"
            )
            assert first.status_code == 200, first.text
            first_page = first.json()
            assert [row["id"] for row in first_page["files"]] == initial_ids[3:1:-1]
            assert first_page["has_more"] is True
            cursor = first_page["next_cursor"]
            assert isinstance(cursor, str) and cursor

            async with factory() as concurrent:
                await as_system(concurrent)
                concurrent.add(
                    StoredFile(
                        id=f"sf_{run_id}_z",
                        user_id=user_id,
                        project_id=None,
                        storage_key=f"generations/{user_id}/new.mp4",
                        category="generated",
                        source_record_type="generation",
                        content_type="video/mp4",
                        status="available",
                        created_at=created_at,
                    )
                )
                await concurrent.execute(
                    delete(StoredFile).where(StoredFile.id == initial_ids[1])
                )
                await concurrent.commit()

            second = await client.get(
                "/api/v1/uploads/files",
                params={
                    "limit": 2,
                    "cursor": cursor,
                    "category": "generated",
                    "q": "video",
                },
            )
            assert second.status_code == 200, second.text
            second_page = second.json()
            assert [row["id"] for row in second_page["files"]] == [initial_ids[0]]
            assert second_page["has_more"] is False
            assert second_page["total"] == 4

            changed_filter = await client.get(
                "/api/v1/uploads/files",
                params={"limit": 2, "cursor": cursor, "category": "upload", "q": "video"},
            )
            assert changed_filter.status_code == 400
    finally:
        app.dependency_overrides.pop(current_user_id, None)
        app.dependency_overrides.pop(db_session, None)
        app.dependency_overrides.pop(require_verified_email, None)
        async with factory() as cleanup:
            await as_system(cleanup)
            await cleanup.execute(delete(StoredFile).where(StoredFile.user_id == user_id))
            await cleanup.commit()
