"""`GET /projects` page contract.

The project list silently capped at 50 rows, so an account with more projects
saw no cue that older work existed. These tests pin the bounded parameters, the
exact `has_more` flag, and the trimming behaviour, without touching PostgreSQL.
"""
from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import ClassVar

import pytest
from app.dependencies import current_user_id, db_session, require_verified_email
from app.main import app
from httpx import ASGITransport, AsyncClient


class FakeProjectRepository:
    rows: list = []
    calls: list[tuple[str, int, int, str | None, str | None]] = []
    cursors: ClassVar[list] = []

    async def list_for_user(
        self, user_id: str, *, limit: int, offset: int,
        query: str | None = None, status: str | None = None,
        cursor=None, archived: bool = False,
    ):
        assert archived is False
        FakeProjectRepository.calls.append((user_id, limit, offset, query, status))
        FakeProjectRepository.cursors.append(cursor)
        return FakeProjectRepository.rows


class FakeMovieService:
    def __init__(self, _session) -> None:
        self.repo = FakeProjectRepository()


@pytest.fixture()
def api(monkeypatch):
    async def verified() -> None:
        return None

    async def user() -> str:
        return "user_project_list_test"

    async def session():
        yield None

    app.dependency_overrides[require_verified_email] = verified
    app.dependency_overrides[current_user_id] = user
    app.dependency_overrides[db_session] = session
    monkeypatch.setattr("app.routers.projects.MovieService", FakeMovieService)
    monkeypatch.setattr("app.routers.projects._project_dict", lambda project: project.id if hasattr(project, "id") else project)
    FakeProjectRepository.rows = []
    FakeProjectRepository.calls = []
    FakeProjectRepository.cursors = []
    try:
        yield AsyncClient(transport=ASGITransport(app=app), base_url="http://test")
    finally:
        app.dependency_overrides.pop(require_verified_email, None)
        app.dependency_overrides.pop(current_user_id, None)
        app.dependency_overrides.pop(db_session, None)


@pytest.mark.asyncio
async def test_default_page_requests_one_extra_row(api):
    response = await api.get("/api/v1/projects")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body == {
        "projects": [],
        "limit": 50,
        "offset": 0,
        "has_more": False,
        "next_cursor": None,
        "archived": False,
    }
    assert FakeProjectRepository.calls == [("user_project_list_test", 51, 0, None, None)]


@pytest.mark.asyncio
async def test_extra_row_is_trimmed_and_reported_as_more(api):
    FakeProjectRepository.rows = [
        SimpleNamespace(id=f"project-{i}", created_at=datetime(2026, 12, 1, tzinfo=UTC))
        for i in range(51)
    ]

    response = await api.get("/api/v1/projects?limit=50&offset=50")

    assert response.status_code == 200, response.text
    body = response.json()
    assert len(body["projects"]) == 50
    assert body["limit"] == 50
    assert body["offset"] == 50
    assert body["has_more"] is True
    assert body["next_cursor"]
    assert FakeProjectRepository.calls == [("user_project_list_test", 51, 50, None, None)]


@pytest.mark.asyncio
async def test_exact_page_does_not_claim_another_page(api):
    FakeProjectRepository.rows = list(range(10))

    response = await api.get("/api/v1/projects?limit=10")

    assert response.status_code == 200, response.text
    body = response.json()
    assert len(body["projects"]) == 10
    assert body["has_more"] is False


@pytest.mark.asyncio
async def test_query_and_status_are_forwarded_to_user_scoped_repository(api):
    response = await api.get("/api/v1/projects?q=summer+launch&status=ready&limit=20")

    assert response.status_code == 200, response.text
    assert FakeProjectRepository.calls == [
        ("user_project_list_test", 21, 0, "summer launch", "ready")
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("query", ["limit=0", "limit=101", "limit=-1", "offset=-1", "status=unknown"])
async def test_out_of_range_paging_is_rejected(api, query: str):
    response = await api.get(f"/api/v1/projects?{query}")

    assert response.status_code == 422, response.text
    assert FakeProjectRepository.calls == []


@pytest.mark.asyncio
async def test_invalid_project_cursor_is_rejected_before_repository_access(api):
    response = await api.get("/api/v1/projects?cursor=not-a-valid-cursor")
    assert response.status_code == 400
    assert FakeProjectRepository.calls == []


@pytest.mark.asyncio
async def test_project_cursor_round_trips_into_the_scoped_repository(api):
    from app.services.movie.project_cursor import encode_project_cursor

    created_at = datetime(2026, 12, 1, tzinfo=UTC)
    cursor = encode_project_cursor(
        user_id="user_project_list_test", created_at=created_at,
        project_id="boundary", query="launch", status="ready",
    )
    response = await api.get("/api/v1/projects", params={"cursor": cursor, "q": "launch", "status": "ready"})
    assert response.status_code == 200, response.text
    assert FakeProjectRepository.cursors == [(created_at, "boundary")]


@pytest.mark.asyncio
@pytest.mark.parametrize("owner,query,status,offset", [
    ("another-owner", "launch", "ready", 0),
    ("user_project_list_test", "changed", "ready", 0),
    ("user_project_list_test", "launch", "failed", 0),
    ("user_project_list_test", "launch", "ready", 1),
])
async def test_project_cursor_rejects_other_owner_filters_and_offset(api, owner, query, status, offset):
    from app.services.movie.project_cursor import encode_project_cursor

    cursor = encode_project_cursor(
        user_id=owner, created_at=datetime(2026, 12, 1, tzinfo=UTC),
        project_id="boundary", query="launch", status="ready",
    )
    response = await api.get("/api/v1/projects", params={"cursor": cursor, "q": query, "status": status, "offset": offset})
    assert response.status_code == 400
    assert FakeProjectRepository.calls == []
