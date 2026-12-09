"""Pure projection rules for the editor read APIs (Phase 1).

These pin the security-sensitive parts of `services/editor/snapshot.py` that do
not need Postgres: when a playable URL may be issued, which revision a stored
document reports, and how a render snapshot is serialized. DB-backed
authorization/round-trips live in tests/integration/test_editor_phase1.py.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.services.editor import snapshot


@pytest.fixture(autouse=True)
def _stub_presign(monkeypatch):
    monkeypatch.setattr(
        snapshot, "presign_download", lambda key, expires=900: f"https://signed/{key}?ttl={expires}"
    )


def _project(timeline=None):
    return SimpleNamespace(metadata_json={"editor_timeline": timeline} if timeline is not None else {})


def _shot(**overrides):
    values = {
        "id": "shot_1",
        "status": "completed",
        "generation_id": "gen_1",
        "generation_history": [],
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _generation(**overrides):
    values = {
        "id": "gen_1",
        "user_id": "user_1",
        "status": "completed",
        "output_s3_key": "generations/user_1/out.mp4",
        "thumbnail_s3_key": "generations/user_1/thumb.webp",
        "duration_seconds": 5,
        "created_at": datetime(2026, 1, 1, tzinfo=UTC),
        "completed_at": datetime(2026, 1, 1, tzinfo=UTC),
        "error_message": None,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_missing_document_reports_revision_zero():
    assert snapshot.timeline_revision(_project()) == 0


def test_v1_document_without_revision_reports_zero():
    assert snapshot.timeline_revision(_project({"version": 1, "clips": []})) == 0


def test_v2_document_reports_its_revision():
    assert snapshot.timeline_revision(_project({"version": 2, "revision": 7})) == 7


def test_shot_versions_maps_every_shot_to_its_selected_generation():
    shots = [_shot(), _shot(id="shot_2", generation_id=None)]
    assert snapshot.shot_versions(shots) == {"shot_1": "gen_1", "shot_2": None}


def test_edit_unlocks_only_with_a_completed_generation():
    assert snapshot.edit_unlocked([_shot()]) is True
    assert snapshot.edit_unlocked([_shot(status="processing")]) is False
    assert snapshot.edit_unlocked([_shot(generation_id=None)]) is False
    assert snapshot.edit_unlocked([]) is False


def test_preview_url_is_issued_for_an_owned_completed_generation():
    now = datetime(2026, 1, 1, tzinfo=UTC)
    preview = snapshot.generation_preview(_generation(), "user_1", now=now)

    assert preview is not None
    assert preview["preview_url"].startswith("https://signed/generations/user_1/out.mp4")
    assert preview["thumbnail_url"].startswith("https://signed/generations/user_1/thumb.webp")
    assert preview["preview_generation_id"] == "gen_1"
    assert preview["preview_expires_at"] == (now + timedelta(seconds=900)).isoformat()


@pytest.mark.parametrize(
    "generation",
    [
        _generation(status="processing"),
        _generation(status="failed"),
        _generation(user_id="someone_else"),
        _generation(output_s3_key="uploads/user_1/out.mp4"),
        _generation(output_s3_key=None),
    ],
)
def test_no_preview_url_for_unsafe_or_unfinished_versions(generation):
    assert snapshot.generation_preview(generation, "user_1") is None


def test_preview_never_leaks_a_thumbnail_outside_the_owned_prefix():
    generation = _generation(thumbnail_s3_key="generations/someone_else/thumb.webp")
    preview = snapshot.generation_preview(generation, "user_1")
    assert preview is not None
    assert preview["thumbnail_url"] is None


def test_render_job_dict_carries_snapshot_and_truncation():
    job = SimpleNamespace(
        id="rj_1",
        render_purpose="preview",
        status="completed",
        current_step="uploading",
        progress_percent=100,
        timeline_revision=4,
        shot_versions_json={"shot_1": "gen_1"},
        output_s3_key="previews/user_1/projects/p/preview_r4_rj_1.mp4",
        duration_seconds=12,
        manifest_json={"truncated": True},
        error=None,
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
        started_at=datetime(2026, 1, 1, tzinfo=UTC),
        completed_at=datetime(2026, 1, 1, tzinfo=UTC),
    )

    payload = snapshot.render_job_dict(job)

    assert payload["purpose"] == "preview"
    assert payload["timeline_revision"] == 4
    assert payload["shot_versions"] == {"shot_1": "gen_1"}
    assert payload["duration_seconds"] == 12.0
    assert payload["truncated"] is True
    assert payload["output_url"].startswith("https://signed/previews/user_1/")


def test_project_asset_dict_prefers_the_original_file_name():
    asset = SimpleNamespace(
        id="asset_1",
        type="audio",
        s3_key="uploads/user_1/editor/track.mp3",
        mime_type="audio/mpeg",
        duration_seconds=42.5,
        asset_metadata={"file_name": "My Song.mp3"},
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
    )

    payload = snapshot.project_asset_dict(asset)

    assert payload["file_name"] == "My Song.mp3"
    assert payload["duration_seconds"] == 42.5
    assert payload["preview_url"].startswith("https://signed/uploads/user_1/")
