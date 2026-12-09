from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.dialects import postgresql

from app.dependencies import current_user_id, db_session, require_verified_email
from app.main import app


class FakeScalars:
    def __init__(self, rows):
        self.rows = rows

    def all(self):
        return self.rows


class FakeResult:
    def __init__(self, *, count=None, rows=None):
        self.count = count
        self.rows = rows or []

    def scalar_one(self):
        return self.count

    def scalars(self):
        return FakeScalars(self.rows)

    def scalar_one_or_none(self):
        return self.rows[0] if self.rows else None


class FakeSession:
    def __init__(self, rows):
        self.rows = rows
        self.statements = []

    async def execute(self, statement):
        self.statements.append(statement)
        if "count(" in str(statement).lower():
            return FakeResult(count=len(self.rows))
        return FakeResult(rows=self.rows)


@pytest.fixture()
def api(monkeypatch):
    file = SimpleNamespace(
        id="stored_1",
        user_id="user_storage_test",
        project_id="project_1",
        storage_key="generations/user_storage_test/private/video.mp4",
        category="generated",
        source_record_type="generation",
        source_record_id="gen_1",
        content_type="video/mp4",
        size_bytes=4096,
        size_verified_at=datetime(2026, 12, 8, tzinfo=UTC),
        status="available",
        created_at=datetime(2026, 12, 8, tzinfo=UTC),
        metadata_json={"file_name": "clip.mp4"},
    )
    fake_session = FakeSession([file])

    async def verified():
        return None

    async def user():
        return "user_storage_test"

    async def session():
        yield fake_session

    app.dependency_overrides[require_verified_email] = verified
    app.dependency_overrides[current_user_id] = user
    app.dependency_overrides[db_session] = session
    monkeypatch.setattr("app.routers.uploads.presign_download", lambda key: f"https://signed.test/{key}")
    try:
        yield AsyncClient(transport=ASGITransport(app=app), base_url="http://test"), fake_session
    finally:
        app.dependency_overrides.pop(require_verified_email, None)
        app.dependency_overrides.pop(current_user_id, None)
        app.dependency_overrides.pop(db_session, None)


@pytest.mark.asyncio
async def test_file_listing_is_paginated_owned_and_never_returns_storage_key(api):
    client, session = api
    response = await client.get("/api/v1/uploads/files?limit=10&offset=0&category=generated&q=video")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total"] == 1
    assert body["has_more"] is False
    assert body["files"][0]["file_name"] == "clip.mp4"
    assert "storage_key" not in body["files"][0]
    first, second = (str(statement.compile(dialect=postgresql.dialect())) for statement in session.statements)
    assert "stored_file.user_id =" in first and "stored_file.user_id =" in second
    assert "stored_file.status IN" in first and "stored_file.status IN" in second
    assert "stored_file.category =" in first and "stored_file.category =" in second
    assert "ILIKE" in first and "ILIKE" in second


@pytest.mark.asyncio
async def test_download_url_is_refreshed_only_for_an_owned_available_file(api):
    client, session = api
    response = await client.get("/api/v1/uploads/files/stored_1/download")

    assert response.status_code == 200, response.text
    assert response.json()["url"].endswith("generations/user_storage_test/private/video.mp4")
    compiled = str(session.statements[-1].compile(dialect=postgresql.dialect()))
    assert "stored_file.user_id =" in compiled
    assert "stored_file.status =" in compiled


@pytest.mark.asyncio
async def test_file_listing_rejects_unknown_category(api):
    client, _ = api
    response = await client.get("/api/v1/uploads/files?category=trash")
    assert response.status_code == 422
