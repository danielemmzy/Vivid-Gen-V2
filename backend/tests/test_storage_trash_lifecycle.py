"""Recoverable stored-file trash: API transitions and the expiry sweep.

The 30-day recovery window is approved policy (PD-71/74-76/94-106). These
tests cover the ordinary application path (router transitions plus the
maintenance sweep) with contained storage adapters.
"""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.exceptions import StoredFileConflictError
from app.dependencies import current_user_id, db_session, require_verified_email
from app.jobs import cleanup
from app.main import app


class FakeResult:
    def __init__(self, row=None):
        self.row = row

    def scalar_one_or_none(self):
        return self.row

    def scalars(self):
        return SimpleNamespace(all=lambda: [self.row] if self.row else [])

    def scalar_one(self):
        return self.row


class FakeSession:
    """Minimal session: returns the first queued row for any select."""

    def __init__(self, row=None):
        self.row = row
        self.commits = 0

    async def execute(self, _statement):
        return FakeResult(self.row)

    async def commit(self):
        self.commits += 1


def _record(**overrides):
    values = {
        "id": "stored_1",
        "user_id": "user_1",
        "project_id": "project_1",
        "storage_key": "generations/user_1/private/clip.mp4",
        "category": "generated",
        "source_record_type": "generation",
        "source_record_id": "gen_1",
        "content_type": "video/mp4",
        "size_bytes": 4096,
        "size_verified_at": datetime(2026, 12, 8, tzinfo=UTC),
        "status": "available",
        "trashed_at": None,
        "retention_until": None,
        "deleted_at": None,
        "metadata_json": {"file_name": "clip.mp4"},
        "created_at": datetime(2026, 12, 8, tzinfo=UTC),
    }
    values.update(overrides)
    return SimpleNamespace(**values)


@pytest.fixture()
def api(monkeypatch):
    record = _record()
    session = FakeSession(record)

    async def _user():
        return "user_1"

    async def _session():
        return session

    app.dependency_overrides[current_user_id] = _user
    app.dependency_overrides[db_session] = _session
    app.dependency_overrides[require_verified_email] = lambda: None
    yield AsyncClient(transport=ASGITransport(app=app), base_url="http://test"), session, record
    app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_trash_moves_an_available_file_into_the_recovery_window(api):
    client, session, record = api
    response = await client.post("/api/v1/uploads/files/stored_1/trash")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "trashed"
    assert body["retention_until"]
    retention = datetime.fromisoformat(body["retention_until"])
    assert timedelta(days=29) < retention - datetime.now(UTC) <= timedelta(days=30)
    assert session.commits == 1


@pytest.mark.asyncio
async def test_trash_is_idempotent_and_keeps_the_original_deadline(api):
    client, _, record = api
    first = await client.post("/api/v1/uploads/files/stored_1/trash")
    deadline = first.json()["retention_until"]

    second = await client.post("/api/v1/uploads/files/stored_1/trash")

    assert second.status_code == 200, second.text
    assert second.json()["retention_until"] == deadline
    assert record.trashed_at is not None


@pytest.mark.asyncio
async def test_restore_returns_a_trashed_file_before_expiry(api):
    client, _, record = api
    await client.post("/api/v1/uploads/files/stored_1/trash")

    response = await client.post("/api/v1/uploads/files/stored_1/restore")

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "available"
    assert record.retention_until is None


@pytest.mark.asyncio
async def test_restore_refuses_after_the_recovery_window(api):
    client, _, record = api
    await client.post("/api/v1/uploads/files/stored_1/trash")
    record.retention_until = datetime.now(UTC) - timedelta(seconds=1)

    response = await client.post("/api/v1/uploads/files/stored_1/restore")

    assert response.status_code == 409, response.text
    assert record.status == "trashed"


@pytest.mark.asyncio
async def test_permanent_delete_requires_the_recovery_window_to_expire(api):
    client, _, record = api
    await client.post("/api/v1/uploads/files/stored_1/trash")

    too_early = await client.delete("/api/v1/uploads/files/stored_1")
    assert too_early.status_code == 409, too_early.text

    record.retention_until = datetime.now(UTC) - timedelta(seconds=1)
    allowed = await client.delete("/api/v1/uploads/files/stored_1")

    assert allowed.status_code == 200, allowed.text
    assert allowed.json()["status"] == "deletion_pending"


@pytest.mark.asyncio
async def test_missing_or_foreign_file_cannot_be_trashed(api):
    client, session, _ = api
    session.row = None

    response = await client.post("/api/v1/uploads/files/stored_missing/trash")

    assert response.status_code == 404, response.text


def test_permanent_delete_transition_is_idempotent():
    from app.services.storage.lifecycle import permanent_delete_transition

    record = _record(status="deletion_pending")
    assert permanent_delete_transition(record).status == "deletion_pending"


@pytest.mark.asyncio
async def test_expiry_sweep_removes_only_expired_unreferenced_objects(monkeypatch):
    expired = _record(
        id="stored_expired",
        status="trashed",
        trashed_at=datetime.now(UTC) - timedelta(days=31),
        retention_until=datetime.now(UTC) - timedelta(days=1),
    )
    session = FakeSession(expired)
    objects = {"generations/user_1/private/clip.mp4"}
    deleted: list[str] = []

    class _Ctx:
        async def __aenter__(self):
            return session

        async def __aexit__(self, *exc):
            return False

    def _delete(key):
        objects.discard(key)
        deleted.append(key)

    monkeypatch.setattr(cleanup, "system_session", lambda: _Ctx())
    monkeypatch.setattr(cleanup, "object_exists", lambda key: key in objects)
    monkeypatch.setattr(cleanup, "delete_object", _delete)
    monkeypatch.setattr(cleanup, "_stored_file_is_referenced", _async_false)

    purged = await cleanup.purge_expired_trashed_files()

    assert purged == 1
    assert deleted == ["generations/user_1/private/clip.mp4"]
    assert expired.status == "deleted"
    assert expired.deleted_at is not None


@pytest.mark.asyncio
async def test_expiry_sweep_keeps_a_still_referenced_asset(monkeypatch):
    expired = _record(
        id="stored_referenced",
        status="deletion_pending",
        trashed_at=datetime.now(UTC) - timedelta(days=31),
        retention_until=datetime.now(UTC) - timedelta(days=1),
    )
    session = FakeSession(expired)
    deleted: list[str] = []

    class _Ctx:
        async def __aenter__(self):
            return session

        async def __aexit__(self, *exc):
            return False

    monkeypatch.setattr(cleanup, "system_session", lambda: _Ctx())
    monkeypatch.setattr(cleanup, "object_exists", lambda _key: True)
    monkeypatch.setattr(cleanup, "delete_object", lambda key: deleted.append(key))
    monkeypatch.setattr(cleanup, "_stored_file_is_referenced", _async_true)

    purged = await cleanup.purge_expired_trashed_files()

    assert purged == 0
    assert deleted == []
    assert expired.status == "deletion_pending"


@pytest.mark.asyncio
async def test_expiry_sweep_defers_when_storage_fails(monkeypatch):
    expired = _record(
        id="stored_failing",
        status="deletion_pending",
        trashed_at=datetime.now(UTC) - timedelta(days=31),
        retention_until=datetime.now(UTC) - timedelta(days=1),
    )
    session = FakeSession(expired)

    class _Ctx:
        async def __aenter__(self):
            return session

        async def __aexit__(self, *exc):
            return False

    def _boom(_key):
        raise RuntimeError("storage unavailable")

    monkeypatch.setattr(cleanup, "system_session", lambda: _Ctx())
    monkeypatch.setattr(cleanup, "object_exists", lambda _key: True)
    monkeypatch.setattr(cleanup, "delete_object", _boom)
    monkeypatch.setattr(cleanup, "_stored_file_is_referenced", _async_false)

    purged = await cleanup.purge_expired_trashed_files()

    assert purged == 0
    assert expired.status == "deletion_pending"


@pytest.mark.asyncio
async def test_sweep_leaves_a_restored_file_alone(monkeypatch):
    restored = _record(status="available")
    session = FakeSession(restored)

    class _Ctx:
        async def __aenter__(self):
            return session

        async def __aexit__(self, *exc):
            return False

    monkeypatch.setattr(cleanup, "system_session", lambda: _Ctx())
    monkeypatch.setattr(cleanup, "object_exists", lambda _key: True)
    monkeypatch.setattr(cleanup, "delete_object", lambda _key: pytest.fail("must not delete"))
    monkeypatch.setattr(cleanup, "_stored_file_is_referenced", _async_false)

    assert await cleanup.purge_expired_trashed_files() == 0
    assert restored.status == "available"


async def _async_false(*_args, **_kwargs):
    return False


async def _async_true(*_args, **_kwargs):
    return True


def test_conflict_error_maps_to_client_visible_409():
    assert StoredFileConflictError("x").http_status == 409


class _SweepSession:
    """Returns queued results in order for successive execute() calls."""

    def __init__(self, jobs, task=None, project=None):
        self.jobs = jobs
        self.task = task
        self.project = project
        self.commits = 0

    async def execute(self, _statement):
        if self.jobs is not None and not getattr(self, "_jobs_read", False):
            self._jobs_read = True
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: self.jobs))
        return FakeResult(self.task)

    async def get(self, model, _key):
        return self.project

    async def commit(self):
        self.commits += 1


def _render_job(**overrides):
    values = {
        "id": "rjob_1",
        "project_id": "project_1",
        "production_id": "production_1",
        "user_id": "user_1",
        "status": "rendering",
        "render_purpose": "master",
        "error": None,
        "current_step": "rendering",
        "completed_at": None,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _patch_sweep(monkeypatch, session, propagated):
    class _Ctx:
        async def __aenter__(self):
            return session

        async def __aexit__(self, *exc):
            return False

    monkeypatch.setattr(cleanup, "system_session", lambda: _Ctx())

    async def _on_task_completed(_session, task_id, *, success, error=None):
        propagated.append((task_id, success))

    monkeypatch.setattr(
        "app.orchestration.scheduler.on_task_completed", _on_task_completed
    )


@pytest.mark.asyncio
async def test_interrupted_render_is_failed_and_its_task_propagated(monkeypatch):
    job = _render_job()
    task = SimpleNamespace(
        id="task_1", status="running", error=None, completed_at=None,
        production_id="production_1",
    )
    project = SimpleNamespace(id="project_1", output_s3_key=None, status="ready", error_message=None)
    session = _SweepSession([job], task=task, project=project)
    propagated: list[tuple[str, bool]] = []
    _patch_sweep(monkeypatch, session, propagated)

    recovered = await cleanup.recover_interrupted_render_jobs()

    assert recovered == 1
    assert job.status == "failed"
    assert job.error == "render_interrupted"
    assert task.status == "failed"
    assert project.status == "failed"
    assert propagated == [("task_1", False)]


@pytest.mark.asyncio
async def test_interrupted_render_keeps_a_playable_project(monkeypatch):
    job = _render_job(id="rjob_2", status="preparing")
    project = SimpleNamespace(
        id="project_1", output_s3_key="renders/previous/master.mp4",
        status="ready", error_message=None,
    )
    session = _SweepSession([job], task=None, project=project)
    propagated: list[tuple[str, bool]] = []
    _patch_sweep(monkeypatch, session, propagated)

    recovered = await cleanup.recover_interrupted_render_jobs()

    assert recovered == 1
    assert job.status == "failed"
    assert project.status == "ready"
    assert project.error_message is None
    assert propagated == []


@pytest.mark.asyncio
async def test_no_stale_render_jobs_means_no_state_change(monkeypatch):
    session = _SweepSession([])
    propagated: list[tuple[str, bool]] = []
    _patch_sweep(monkeypatch, session, propagated)

    assert await cleanup.recover_interrupted_render_jobs() == 0
    assert propagated == []
