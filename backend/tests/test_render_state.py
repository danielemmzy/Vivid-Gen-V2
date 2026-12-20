"""Render-state rules: master promotion, staleness, preview isolation."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.services.editor.render_state import (
    CurrentMaster,
    can_promote_master,
    is_active,
    is_render_stale,
    is_terminal,
    preview_is_truncated,
    preview_may_mutate_project,
    preview_output_duration,
    project_status_after_render_failure,
    promote_master_update,
    render_stale_reasons,
)

NOW = datetime(2026, 11, 11, 12, 0, tzinfo=UTC)


def master(**overrides) -> CurrentMaster:
    values = {
        "render_job_id": "rjob_old",
        "created_at": NOW - timedelta(hours=1),
        "timeline_revision": 3,
        "output_s3_key": "generations/u/projects/p/master_r3.mp4",
    }
    values.update(overrides)
    return CurrentMaster(**values)


def test_failed_render_never_promotes() -> None:
    decision = can_promote_master(
        status="failed",
        purpose="master",
        output_s3_key="generations/u/projects/p/job.mp4",
        candidate_created_at=NOW,
        candidate_job_id="rjob_new",
        current_master=master(),
    )

    assert decision.allowed is False
    assert decision.reason == "not_completed"


def test_preview_never_promotes_even_when_completed() -> None:
    decision = can_promote_master(
        status="completed",
        purpose="preview",
        output_s3_key="previews/u/projects/p/preview.mp4",
        candidate_created_at=NOW,
        candidate_job_id="rjob_preview",
        current_master=None,
    )

    assert decision.allowed is False
    assert decision.reason == "not_master"


def test_missing_output_never_promotes() -> None:
    decision = can_promote_master(
        status="completed",
        purpose="master",
        output_s3_key="  ",
        candidate_created_at=NOW,
        candidate_job_id="rjob_new",
        current_master=None,
    )

    assert decision.allowed is False
    assert decision.reason == "missing_output"


def test_first_successful_master_promotes() -> None:
    decision = can_promote_master(
        status="completed",
        purpose="master",
        output_s3_key="generations/u/projects/p/job.mp4",
        candidate_created_at=NOW,
        candidate_job_id="rjob_new",
        current_master=None,
    )

    assert decision.allowed is True


def test_newer_render_replaces_older_master() -> None:
    decision = can_promote_master(
        status="completed",
        purpose="master",
        output_s3_key="generations/u/projects/p/new.mp4",
        candidate_created_at=NOW,
        candidate_job_id="rjob_new",
        current_master=master(),
    )

    assert decision.allowed is True


def test_older_render_cannot_replace_newer_export() -> None:
    decision = can_promote_master(
        status="completed",
        purpose="master",
        output_s3_key="generations/u/projects/p/old.mp4",
        candidate_created_at=NOW - timedelta(hours=2),
        candidate_job_id="rjob_older",
        current_master=master(),
    )

    assert decision.allowed is False
    assert decision.reason == "stale_render"


def test_equal_timestamp_is_treated_as_ambiguous_and_blocked() -> None:
    decision = can_promote_master(
        status="completed",
        purpose="master",
        output_s3_key="generations/u/projects/p/equal.mp4",
        candidate_created_at=NOW,
        candidate_job_id="rjob_other",
        current_master=master(created_at=NOW),
    )

    assert decision.allowed is False
    assert decision.reason == "stale_render"


def test_missing_timestamp_blocks_a_different_job() -> None:
    decision = can_promote_master(
        status="completed",
        purpose="master",
        output_s3_key="generations/u/projects/p/new.mp4",
        candidate_created_at=None,
        candidate_job_id="rjob_new",
        current_master=master(),
    )

    assert decision.allowed is False
    assert decision.reason == "ambiguous_order"


def test_same_job_is_idempotent() -> None:
    decision = can_promote_master(
        status="completed",
        purpose="master",
        output_s3_key="generations/u/projects/p/new.mp4",
        candidate_created_at=NOW,
        candidate_job_id="rjob_old",
        current_master=master(),
    )

    assert decision.allowed is True


def test_promotion_update_contains_only_master_fields() -> None:
    update = promote_master_update(
        status="completed",
        purpose="master",
        output_s3_key="generations/u/projects/p/new.mp4",
        duration_seconds=12.5,
        timeline_revision=4,
        candidate_created_at=NOW,
        candidate_job_id="rjob_new",
        current_master=master(),
    )

    assert update == {
        "output_s3_key": "generations/u/projects/p/new.mp4",
        "output_duration_seconds": 12.5,
        "rendered_revision": 4,
        "rendered_render_job_id": "rjob_new",
    }
    assert promote_master_update(
        status="completed",
        purpose="preview",
        output_s3_key="previews/u/projects/p/preview.mp4",
        duration_seconds=12.5,
        timeline_revision=4,
        candidate_created_at=NOW,
        candidate_job_id="rjob_preview",
        current_master=master(),
    ) is None


def test_preview_cannot_mutate_project() -> None:
    assert preview_may_mutate_project() is False


def test_status_helpers() -> None:
    assert is_terminal("completed")
    assert is_terminal("failed")
    assert not is_terminal("rendering")
    assert is_active("queued")
    assert is_active("uploading")
    assert not is_active("completed")


def test_failed_render_keeps_the_project_ready_when_a_master_exists() -> None:
    assert project_status_after_render_failure(has_previous_master=True) == "ready"


def test_failed_first_render_marks_the_project_failed() -> None:
    assert project_status_after_render_failure(has_previous_master=False) == "failed"


@pytest.mark.parametrize(
    ("latest", "timeline_revision", "shot_versions", "expected"),
    [
        (None, 1, {"shot_1": "gen_1"}, ["never_rendered"]),
        ({"status": "failed"}, 1, {"shot_1": "gen_1"}, ["never_rendered"]),
        (
            {"status": "completed", "timeline_revision": 2, "shot_versions": {"shot_1": "gen_1"}},
            3,
            {"shot_1": "gen_1"},
            ["timeline_edited"],
        ),
        (
            {"status": "completed", "timeline_revision": 2, "shot_versions": {"shot_1": "gen_1"}},
            2,
            {"shot_1": "gen_2"},
            ["shot_regenerated"],
        ),
        (
            {"status": "completed", "timeline_revision": 2, "shot_versions": {"shot_1": "gen_1"}},
            3,
            {"shot_1": "gen_2"},
            ["timeline_edited", "shot_regenerated"],
        ),
    ],
)
def test_stale_reasons(latest, timeline_revision, shot_versions, expected) -> None:
    assert render_stale_reasons(
        latest_master=latest,
        timeline_revision=timeline_revision,
        shot_versions=shot_versions,
    ) == expected


def test_clean_render_is_not_stale() -> None:
    assert not is_render_stale(
        latest_master={
            "status": "completed",
            "timeline_revision": 7,
            "shot_versions": {"shot_1": "gen_1", "shot_2": "gen_2"},
        },
        timeline_revision=7,
        shot_versions={"shot_1": "gen_1", "shot_2": "gen_2"},
    )


def test_preview_truncation_is_explicit_and_never_silent() -> None:
    assert preview_is_truncated(requested_duration_seconds=121, preview_max_seconds=120)
    assert not preview_is_truncated(requested_duration_seconds=120, preview_max_seconds=120)
    assert preview_output_duration(requested_duration_seconds=300, preview_max_seconds=120) == 120
    assert preview_output_duration(requested_duration_seconds=45, preview_max_seconds=120) == 45


def test_preview_snapshot_is_current_only_when_timeline_and_shots_match() -> None:
    from app.services.editor.render_state import preview_snapshot_is_current

    assert preview_snapshot_is_current(
        requested_revision=4,
        requested_shot_versions={"shot_1": "gen_1"},
        current_revision=4,
        current_shot_versions={"shot_1": "gen_1"},
    )
    assert not preview_snapshot_is_current(
        requested_revision=4,
        requested_shot_versions={"shot_1": "gen_1"},
        current_revision=5,
        current_shot_versions={"shot_1": "gen_1"},
    )
    assert not preview_snapshot_is_current(
        requested_revision=4,
        requested_shot_versions={"shot_1": "gen_1"},
        current_revision=4,
        current_shot_versions={"shot_1": "gen_2"},
    )


def test_supersede_previous_attempt_retires_only_active_jobs():
    from datetime import UTC, datetime
    from types import SimpleNamespace

    from app.services.editor import render_state

    now = datetime(2026, 12, 20, tzinfo=UTC)
    active = SimpleNamespace(status="rendering", error=None, completed_at=None)
    assert render_state.supersede_previous_attempt(active, now=now) is True
    assert active.status == "failed"
    assert active.error == "superseded_by_retry"
    assert active.completed_at == now

    done = SimpleNamespace(status="completed", error=None, completed_at=now)
    assert render_state.supersede_previous_attempt(done, now=now) is False
    assert done.status == "completed"


def test_interrupted_render_deadline_outlasts_a_full_retry_cycle():
    from app.services.editor import render_state

    assert render_state.interrupted_render_deadline_seconds(900) == 1800
    assert render_state.interrupted_render_deadline_seconds(7200) == 14400
