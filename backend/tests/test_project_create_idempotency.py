from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient

from app.dependencies import current_user_id, db_session, require_verified_email
from app.main import app
from app.models.project import Project
from app.routers.projects import _project_dict


class FakeSession:
    def __init__(self) -> None:
        self.projects: dict[str, Project] = {}
        self.pending: list[Project] = []
        self.project_creates = 0
        self.rollbacks = 0
        self.race_on_commit = False

    async def get(self, _model, project_id: str):
        return self.projects.get(project_id)

    async def execute(self, statement, params=None):
        """The creation path takes the owner-scoped advisory lock.

        A unit double cannot model PostgreSQL locking; it records the call so the
        ordering (lock before insert) is testable, and the real serialization is
        covered by the PostgreSQL concurrency regressions.
        """
        self.lock_calls = getattr(self, "lock_calls", [])
        self.lock_calls.append(str(statement))
        return None

    def add(self, row: Project) -> None:
        self.project_creates += 1
        self.pending.append(row)

    async def commit(self) -> None:
        if self.race_on_commit:
            from copy import deepcopy

            from sqlalchemy.exc import IntegrityError

            self.race_on_commit = False
            for row in self.pending:
                self.projects[row.id] = deepcopy(row)
            self.pending.clear()
            raise IntegrityError("INSERT", {}, Exception("duplicate primary key"))
        for row in self.pending:
            self.projects[row.id] = row
        self.pending.clear()

    async def rollback(self) -> None:
        self.pending.clear()
        self.rollbacks += 1


@pytest.fixture()
def api(monkeypatch):
    state = {"session": FakeSession()}

    async def verified() -> None:
        return None

    async def user() -> str:
        return "user_project_create_test"

    async def session():
        yield state["session"]

    app.dependency_overrides[require_verified_email] = verified
    app.dependency_overrides[current_user_id] = user
    app.dependency_overrides[db_session] = session
    monkeypatch.setattr("app.routers.projects._project_dict", lambda row: {"id": row.id, "title": row.title})
    try:
        yield AsyncClient(transport=ASGITransport(app=app), base_url="http://test"), state
    finally:
        app.dependency_overrides.pop(require_verified_email, None)
        app.dependency_overrides.pop(current_user_id, None)
        app.dependency_overrides.pop(db_session, None)


@pytest.mark.asyncio
async def test_replayed_project_create_returns_existing_project(api):
    client, state = api
    body = {
        "title": "Lighthouse short",
        "description": "A quiet story at sea.",
        "aspect_ratio": "16:9",
        "resolution": "720p",
    }

    first = await client.post("/api/v1/projects", json=body, headers={"Idempotency-Key": "director-project-key-1"})
    replay = await client.post("/api/v1/projects", json=body, headers={"Idempotency-Key": "director-project-key-1"})

    assert first.status_code == 200, first.text
    assert replay.status_code == 200, replay.text
    assert first.json()["id"] == replay.json()["id"]
    assert state["session"].project_creates == 1


@pytest.mark.asyncio
async def test_project_create_rejects_reusing_key_with_changed_payload(api):
    client, state = api
    headers = {"Idempotency-Key": "director-project-key-2"}
    first = await client.post("/api/v1/projects", json={"title": "First"}, headers=headers)
    changed = await client.post("/api/v1/projects", json={"title": "Second"}, headers=headers)

    assert first.status_code == 200, first.text
    assert changed.status_code == 409, changed.text
    assert state["session"].project_creates == 1


@pytest.mark.asyncio
async def test_project_create_requires_request_identity(api):
    client, state = api
    response = await client.post("/api/v1/projects", json={"title": "No key"})

    assert response.status_code == 422, response.text
    assert state["session"].project_creates == 0


@pytest.mark.asyncio
async def test_concurrent_project_create_primary_key_race_reuses_matching_row(api):
    client, state = api
    body = {"title": "Concurrent brief", "description": "Same action"}
    headers = {"Idempotency-Key": "director-project-race"}
    state["session"].race_on_commit = True

    response = await client.post("/api/v1/projects", json=body, headers=headers)

    assert response.status_code == 200, response.text
    assert response.json()["id"].startswith("proj_")
    assert state["session"].rollbacks == 1


def test_project_response_does_not_expose_internal_idempotency_metadata():
    project = Project(
        id="proj_private",
        user_id="user_project_create_test",
        title="Private brief",
        description=None,
        aspect_ratio="16:9",
        resolution="1080p",
        metadata_json={
            "_project_create_identity": {
                "key_hash": "private-key-hash",
                "request_fingerprint": "private-request-hash",
            }
        },
    )

    response = _project_dict(project)

    assert "_project_create_identity" not in response
    assert "private-key-hash" not in repr(response)
    assert "private-request-hash" not in repr(response)
