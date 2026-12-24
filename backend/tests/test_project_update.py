"""`PATCH /projects/{id}` contract.

A project could only be named at creation, so a typo was permanent. These
tests pin the parts a happy-path integration test cannot: a partial body must
not blank the other field, `description: null` must clear it, and blank or
empty input is rejected instead of reporting a no-op success.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient

from app.dependencies import current_user_id, db_session, require_verified_email
from app.main import app


def _project() -> SimpleNamespace:
    return SimpleNamespace(
        id="proj_update_test",
        title="Original title",
        description="Original description",
        status="draft",
        aspect_ratio="16:9",
        resolution="1080p",
        output_s3_key=None,
        error_message=None,
        metadata_json={},
        current_production_id=None,
        rendered_revision=0,
        rendered_render_job_id=None,
        archived_at=None,
    )


class FakeRepository:
    def __init__(self, project):
        self.project = project
        self.lookups: list[tuple[str, str]] = []

    async def get_owned(self, project_id: str, user_id: str):
        self.lookups.append((project_id, user_id))
        if self.project and self.project.id == project_id:
            return self.project
        return None


class FakeMovieService:
    project = None
    lookups: list[tuple[str, str]] = []

    def __init__(self, _session) -> None:
        self.repo = FakeRepository(FakeMovieService.project)


class FakeSession:
    def __init__(self) -> None:
        self.commits = 0
        self.refreshed: list[object] = []
        self.statements: list[object] = []

    async def commit(self) -> None:
        self.commits += 1

    async def refresh(self, row) -> None:
        self.refreshed.append(row)

    async def execute(self, statement, *args, **kwargs):
        # The update re-applies the transaction-local RLS owner context before
        # the refresh; the fake records the statement instead of running it.
        self.statements.append(statement)
        return None


@pytest.fixture()
def api(monkeypatch):
    FakeMovieService.project = _project()
    FakeMovieService.lookups = []
    state = {"session": None}

    async def verified() -> None:
        return None

    async def user() -> str:
        return "user_update_test"

    async def session():
        state["session"] = FakeSession()
        yield state["session"]

    app.dependency_overrides[require_verified_email] = verified
    app.dependency_overrides[current_user_id] = user
    app.dependency_overrides[db_session] = session
    monkeypatch.setattr("app.routers.projects.MovieService", FakeMovieService)
    try:
        yield AsyncClient(transport=ASGITransport(app=app), base_url="http://test"), state
    finally:
        app.dependency_overrides.pop(require_verified_email, None)
        app.dependency_overrides.pop(current_user_id, None)
        app.dependency_overrides.pop(db_session, None)


@pytest.mark.asyncio
async def test_title_only_update_keeps_the_description(api):
    client, state = api

    response = await client.patch(
        "/api/v1/projects/proj_update_test", json={"title": "  Renamed project  "}
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["title"] == "Renamed project"
    assert body["description"] == "Original description"
    assert FakeMovieService.project.title == "Renamed project"
    assert FakeMovieService.project.description == "Original description"
    assert state["session"].commits == 1
    assert state["session"].refreshed == [FakeMovieService.project]


@pytest.mark.asyncio
async def test_null_description_clears_it(api):
    client, _ = api

    response = await client.patch(
        "/api/v1/projects/proj_update_test", json={"description": None}
    )

    assert response.status_code == 200, response.text
    assert response.json()["description"] is None
    assert response.json()["title"] == "Original title"
    assert FakeMovieService.project.description is None


@pytest.mark.asyncio
async def test_delete_style_whitespace_description_becomes_null(api):
    client, _ = api

    response = await client.patch(
        "/api/v1/projects/proj_update_test", json={"description": "   "}
    )

    assert response.status_code == 200, response.text
    assert response.json()["description"] is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "payload",
    [{}, {"title": ""}, {"title": "   "}, {"title": None}],
)
async def test_blank_or_empty_updates_are_rejected(api, payload):
    client, state = api

    response = await client.patch("/api/v1/projects/proj_update_test", json=payload)

    assert response.status_code in (400, 422), response.text
    assert FakeMovieService.project.title == "Original title"
    assert FakeMovieService.project.description == "Original description"
    # Nothing was written, so nothing may be committed.
    assert state["session"] is None or state["session"].commits == 0


@pytest.mark.asyncio
async def test_another_users_project_is_a_404(api):
    client, _ = api

    response = await client.patch("/api/v1/projects/proj_someone_else", json={"title": "Mine now"})

    assert response.status_code == 404, response.text
    assert response.json()["error"]["code"] == "PROJECT_NOT_FOUND"
    assert FakeMovieService.project.title == "Original title"
