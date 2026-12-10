"""A preview allowance is consumed only after storage confirms the output."""

from types import SimpleNamespace

import pytest

from app.core.exceptions import StorageUnavailableError
from app.jobs import preview
from app.models.render_job import RenderJob


@pytest.mark.asyncio
async def test_missing_preview_object_is_not_usable(monkeypatch):
    monkeypatch.setattr(preview, "object_exists", lambda _key: False)

    with pytest.raises(StorageUnavailableError, match="not available in Vivid storage"):
        await preview._ensure_preview_available("previews/user/project/job.mp4")


@pytest.mark.asyncio
async def test_stored_preview_object_can_be_completed(monkeypatch):
    seen = []

    def exists(key):
        seen.append(key)
        return True

    monkeypatch.setattr(preview, "object_exists", exists)

    await preview._ensure_preview_available("previews/user/project/job.mp4")

    assert seen == ["previews/user/project/job.mp4"]


def test_superseded_queued_preview_fails_without_exposing_output():
    job = RenderJob(
        id="preview_1",
        project_id="project_1",
        user_id="user_1",
        status="queued",
        render_purpose="preview",
        timeline_revision=3,
        shot_versions_json={"shot_1": "generation_1"},
    )
    project = SimpleNamespace(metadata_json={"editor_timeline": {"revision": 4}})
    shots = [SimpleNamespace(id="shot_1", generation_id="generation_1")]

    rejected = preview._reject_superseded_preview(
        job, project, shots, when="before"
    )

    assert rejected is True
    assert job.status == "failed"
    assert job.output_s3_key is None
    assert job.completed_at is not None
    assert "timeline changed before" in (job.error or "").lower()
