"""Shorts runs are persisted so an interrupted request is recoverable."""

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient

from app.dependencies import current_user_id, db_session, require_verified_email
from app.main import app
from app.workflows import shorts as shorts_workflow

SOURCE_KEY = "generations/user_1/existing-source.mp4"


def _project(**overrides):
    values = {
        "id": "project_1",
        "user_id": "user_1",
        "created_at": datetime(2026, 12, 20, tzinfo=UTC),
        "metadata_json": None,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _asset(clip_id: str):
    return SimpleNamespace(
        id=clip_id,
        project_id="project_1",
        user_id="user_1",
        s3_key=f"generations/user_1/projects/project_1/shorts/{clip_id}.mp4",
        duration_seconds=12.5,
        asset_metadata={"kind": "short"},
    )


class FakeResult:
    def __init__(self, rows=None):
        self.rows = rows or []

    def scalars(self):
        return SimpleNamespace(all=lambda: self.rows)

    def scalar_one_or_none(self):
        return self.rows[0] if self.rows else None


class FakeSession:
    def __init__(self, *, projects=(), assets=()):
        self.projects = list(projects)
        self.assets = list(assets)
        self.commits = 0
        self.rollbacks = 0

    async def execute(self, statement):
        sql = str(statement).lower()
        if "from core.project" in sql:
            return FakeResult(self.projects)
        if "from core.asset" in sql:
            return FakeResult(self.assets)
        return FakeResult([])

    def add(self, _row):
        return None

    async def commit(self):
        self.commits += 1

    async def rollback(self):
        self.rollbacks += 1


@pytest.fixture()
def client_factory(monkeypatch):
    created = []

    def _make(session):
        async def _user():
            return "user_1"

        async def _session():
            return session

        app.dependency_overrides[current_user_id] = _user
        app.dependency_overrides[db_session] = _session
        app.dependency_overrides[require_verified_email] = lambda: None
        created.append(session)
        return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")

    yield _make
    app.dependency_overrides.clear()


def test_job_state_accumulates_clips_without_losing_the_start_time():
    project = _project()

    first = shorts_workflow.record_shorts_job(
        project, status="processing", source_key=SOURCE_KEY, max_clips=3, clip_ids=["a"],
    )
    second = shorts_workflow.record_shorts_job(
        project, status="processing", source_key=SOURCE_KEY, max_clips=3, clip_ids=["a", "b"],
    )

    assert shorts_workflow.shorts_job_state(project)["clip_ids"] == ["a", "b"]
    assert first["started_at"] == second["started_at"]
    assert second["status"] == "processing"


def test_job_state_keeps_the_failure_reason():
    project = _project()

    state = shorts_workflow.record_shorts_job(
        project, status="failed", source_key=SOURCE_KEY, max_clips=2, error="transcript provider down",
    )

    assert state["status"] == "failed"
    assert state["error"] == "transcript provider down"


@pytest.mark.asyncio
async def test_completed_run_is_read_back_instead_of_rerun(client_factory, monkeypatch):
    project = _project()
    shorts_workflow.record_shorts_job(
        project, status="completed", source_key=SOURCE_KEY, max_clips=5, clip_ids=["clip_1"],
    )
    session = FakeSession(projects=[project], assets=[_asset("clip_1")])

    async def _must_not_run(*_args, **_kwargs):
        raise AssertionError("a completed Shorts run must not be executed twice")

    monkeypatch.setattr("app.routers.workflows.generate_shorts", _must_not_run)
    client = client_factory(session)

    response = await client.post("/api/v1/workflows/shorts", json={"source_video_s3_key": SOURCE_KEY})

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["project_id"] == "project_1"
    assert body["job_status"] == "completed"
    assert [clip["id"] for clip in body["clips"]] == ["clip_1"]


@pytest.mark.asyncio
async def test_processing_run_refuses_a_second_expensive_submission(client_factory):
    project = _project()
    shorts_workflow.record_shorts_job(
        project, status="processing", source_key=SOURCE_KEY, max_clips=5, clip_ids=[],
    )
    session = FakeSession(projects=[project])
    client = client_factory(session)

    response = await client.post("/api/v1/workflows/shorts", json={"source_video_s3_key": SOURCE_KEY})

    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == "SHORTS_JOB_IN_PROGRESS"


@pytest.mark.asyncio
async def test_status_endpoint_recovers_an_interrupted_run(client_factory):
    project = _project()
    shorts_workflow.record_shorts_job(
        project, status="processing", source_key=SOURCE_KEY, max_clips=5, clip_ids=["clip_1"],
    )
    session = FakeSession(projects=[project], assets=[_asset("clip_1")])
    client = client_factory(session)

    response = await client.get("/api/v1/workflows/shorts", params={"source_video_s3_key": SOURCE_KEY})

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["job_status"] == "processing"
    assert [clip["id"] for clip in body["clips"]] == ["clip_1"]


@pytest.mark.asyncio
async def test_status_endpoint_hides_a_video_this_account_never_submitted(client_factory):
    session = FakeSession(projects=[_project(metadata_json=None)])
    client = client_factory(session)

    response = await client.get(
        "/api/v1/workflows/shorts",
        params={"source_video_s3_key": "generations/other_user/private.mp4"},
    )

    assert response.status_code == 404, response.text


@pytest.mark.asyncio
async def test_pipeline_failure_is_recorded_and_propagated(client_factory, monkeypatch):
    project = _project()
    session = FakeSession(projects=[project])

    def _boom(*_args, **_kwargs):
        raise RuntimeError("ffmpeg exited 1")

    monkeypatch.setattr(shorts_workflow, "download_to_path", lambda *_args: None)
    monkeypatch.setattr(shorts_workflow, "get_transcription_provider", _boom)

    with pytest.raises(RuntimeError):
        await shorts_workflow.generate_shorts(
            session, "user_1", project,
            shorts_workflow.ShortsRequest(source_video_s3_key=SOURCE_KEY),
        )

    state = shorts_workflow.shorts_job_state(project)
    assert state["status"] == "failed"
    assert "ffmpeg exited 1" in state["error"]
