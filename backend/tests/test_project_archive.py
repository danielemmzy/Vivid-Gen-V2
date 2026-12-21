"""Project archive contract (PD-77 / PD-78).

The archive is a separate view of the same project rows, bound to the same
owner-scoped continuation rules. These tests pin the API surface, the archive
scope on the list, and the restore rule that must never create a second active
project.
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
    calls: list[dict] = []
    archived_rows: list = []
    project: object | None = None
    blocker: object | None = None
    locks: list[str] = []

    async def list_for_user(self, user_id: str, *, limit: int, offset: int = 0,
                            query=None, status=None, cursor=None, archived: bool = False):
        FakeProjectRepository.calls.append(
            {"user_id": user_id, "limit": limit, "offset": offset,
             "query": query, "status": status, "archived": archived}
        )
        return FakeProjectRepository.archived_rows if archived else FakeProjectRepository.rows

    async def get_owned(self, project_id: str, user_id: str):
        return FakeProjectRepository.project

    async def lock_owner_project_slot(self, user_id: str) -> None:
        FakeProjectRepository.locks.append(user_id)

    async def find_active_blocker(self, user_id: str, *, exclude_project_id: str,
                                  active_statuses):
        FakeProjectRepository.calls.append(
            {"check": "active_blocker", "user_id": user_id,
             "exclude": exclude_project_id, "statuses": list(active_statuses)}
        )
        return FakeProjectRepository.blocker


class FakeMovieService:
    def __init__(self, _session) -> None:
        self.repo = FakeProjectRepository()


@pytest.fixture()
def api(monkeypatch):
    async def verified() -> None:
        return None

    async def user() -> str:
        return "user_archive_test"

    async def session():
        yield SimpleNamespace(commit=_commit, rollback=_commit)

    async def _commit():
        return None

    app.dependency_overrides[require_verified_email] = verified
    app.dependency_overrides[current_user_id] = user
    app.dependency_overrides[db_session] = session
    monkeypatch.setattr("app.routers.projects.MovieService", FakeMovieService)
    monkeypatch.setattr("app.services.movie.service.ProjectRepository", lambda _s: FakeProjectRepository())
    monkeypatch.setattr(
        "app.routers.projects._project_dict",
        lambda project: {"id": project.id, "archived_at": project.archived_at.isoformat() if project.archived_at else None},
    )
    FakeProjectRepository.rows = []
    FakeProjectRepository.archived_rows = []
    FakeProjectRepository.calls = []
    FakeProjectRepository.project = None
    FakeProjectRepository.blocker = None
    FakeProjectRepository.locks = []
    try:
        yield AsyncClient(transport=ASGITransport(app=app), base_url="http://test")
    finally:
        app.dependency_overrides.pop(require_verified_email, None)
        app.dependency_overrides.pop(current_user_id, None)
        app.dependency_overrides.pop(db_session, None)


def _project(**overrides):
    base = {
        "id": "proj_1",
        "title": "Lighthouse",
        "status": "ready",
        "archived_at": None,
        "created_at": datetime(2026, 12, 1, tzinfo=UTC),
    }
    base.update(overrides)
    return SimpleNamespace(**base)


@pytest.mark.asyncio
async def test_list_defaults_to_the_active_library(api):
    response = await api.get("/api/v1/projects")

    assert response.status_code == 200, response.text
    assert response.json()["archived"] is False
    assert FakeProjectRepository.calls[0]["archived"] is False


@pytest.mark.asyncio
async def test_archive_view_is_a_separate_scoped_page(api):
    FakeProjectRepository.archived_rows = [_project(archived_at=datetime(2026, 12, 2, tzinfo=UTC))]

    response = await api.get("/api/v1/projects?archived=true")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["archived"] is True
    assert body["projects"][0]["archived_at"] is not None
    assert FakeProjectRepository.calls == [
        {"user_id": "user_archive_test", "limit": 51, "offset": 0,
         "query": None, "status": None, "archived": True}
    ]


@pytest.mark.asyncio
async def test_archiving_hides_the_project_without_changing_status(api):
    project = _project(status="generating")
    FakeProjectRepository.project = project

    response = await api.post("/api/v1/projects/proj_1/archive")

    assert response.status_code == 200, response.text
    assert project.status == "generating"
    assert project.archived_at is not None


@pytest.mark.asyncio
async def test_archive_is_idempotent(api):
    stamped = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)
    project = _project(archived_at=stamped)
    FakeProjectRepository.project = project

    response = await api.post("/api/v1/projects/proj_1/archive")

    assert response.status_code == 200, response.text
    assert project.archived_at == stamped


@pytest.mark.asyncio
async def test_restore_is_refused_while_another_project_is_active(api):
    blocking = _project(id="proj_active", title="Active one", status="awaiting_approval")
    restored = _project(id="proj_1", archived_at=datetime(2026, 12, 2, tzinfo=UTC))
    FakeProjectRepository.project = restored
    FakeProjectRepository.blocker = blocking

    response = await api.post("/api/v1/projects/proj_1/unarchive")

    assert response.status_code == 409, response.text
    body = response.json()["error"]
    assert body["code"] == "PROJECT_ARCHIVE_CONFLICT"
    assert body["blocking_project_id"] == "proj_active"
    assert body["blocking_project_title"] == "Active one"
    assert restored.archived_at is not None


@pytest.mark.asyncio
async def test_restore_succeeds_when_no_other_project_is_active(api):
    restored = _project(id="proj_1", archived_at=datetime(2026, 12, 2, tzinfo=UTC))
    FakeProjectRepository.project = restored
    FakeProjectRepository.blocker = None

    response = await api.post("/api/v1/projects/proj_1/unarchive")

    assert response.status_code == 200, response.text
    assert restored.archived_at is None


@pytest.mark.asyncio
async def test_restore_of_a_non_archived_project_is_a_no_op(api):
    project = _project()
    FakeProjectRepository.project = project
    FakeProjectRepository.blocker = _project(id="proj_active", status="planning")

    response = await api.post("/api/v1/projects/proj_1/unarchive")

    assert response.status_code == 200, response.text
    assert project.archived_at is None


@pytest.mark.asyncio
async def test_repeated_restore_is_a_successful_no_op(api):
    """A second restore returns success, does not mutate, and does not conflict.

    Regression: the no-op branch rolled back and then returned the ORM instance,
    so the endpoint serialized expired attributes and failed instead of returning
    the project. A conflict also must not appear merely because another project
    became active after the first restore.
    """
    restored = _project(archived_at=None, status="generating")
    FakeProjectRepository.project = restored
    # A project that became active after the first restore must not matter here.
    FakeProjectRepository.blocker = _project(id="proj_now_active", status="planning")

    response = await api.post("/api/v1/projects/proj_1/unarchive")

    assert response.status_code == 200, response.text
    assert restored.archived_at is None
    assert restored.status == "generating"
    # The authority check is only consulted for an archived project.
    assert not [c for c in FakeProjectRepository.calls if c.get("check") == "active_blocker"]
    assert FakeProjectRepository.locks, "the owner slot lock must still be taken"
