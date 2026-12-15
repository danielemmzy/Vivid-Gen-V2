from datetime import UTC, datetime
from types import SimpleNamespace

from app.services.editor.snapshot import generation_version_dict, render_job_dict
from app.mappers.project import public_project_error_message


def test_project_error_projection_hides_worker_and_provider_diagnostics():
    sentinel = "API_KEY=private-sentinel provider trace stack frame"

    public_message = public_project_error_message(sentinel)

    assert public_message is not None
    assert "private-sentinel" not in public_message
    assert "API_KEY" not in public_message
    assert public_message == (
        "This project could not be completed. Your saved work is safe. "
        "Try again or contact support if the problem continues."
    )


def test_project_without_error_has_no_public_error_message():
    assert public_project_error_message(None) is None
    assert public_project_error_message("") is None


def test_shot_version_projection_hides_raw_generation_diagnostics():
    sentinel = "AWS_SECRET_ACCESS_KEY=private-sentinel provider traceback"
    generation = SimpleNamespace(
        id="gen_private_failure",
        status="failed",
        created_at=datetime(2026, 12, 10, tzinfo=UTC),
        completed_at=datetime(2026, 12, 10, tzinfo=UTC),
        duration_seconds=None,
        error_message=sentinel,
        user_id="user_private_failure",
        output_s3_key=None,
        thumbnail_s3_key=None,
    )

    response = generation_version_dict(
        generation, selected=False, user_id="user_private_failure"
    )

    assert sentinel not in str(response)
    assert response["error_message"] == (
        "This project could not be completed. Your saved work is safe. "
        "Try again or contact support if the problem continues."
    )


def test_render_job_projection_hides_raw_worker_diagnostics():
    sentinel = "AWS_SECRET_ACCESS_KEY=render-private-sentinel ffmpeg traceback"
    render_job = SimpleNamespace(
        id="render_private_failure",
        render_purpose="master",
        status="failed",
        current_step="failed",
        progress_percent=40,
        timeline_revision=2,
        shot_versions_json={},
        output_s3_key=None,
        duration_seconds=None,
        manifest_json={},
        error=sentinel,
        created_at=datetime(2026, 12, 10, tzinfo=UTC),
        started_at=datetime(2026, 12, 10, tzinfo=UTC),
        completed_at=datetime(2026, 12, 10, tzinfo=UTC),
    )

    response = render_job_dict(render_job)

    assert sentinel not in str(response)
    assert response["error"] == (
        "This project could not be completed. Your saved work is safe. "
        "Try again or contact support if the problem continues."
    )
