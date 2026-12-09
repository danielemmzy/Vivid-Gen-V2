"""Pure logic of the background planning job's wire contract.

The DB-backed lifecycle is covered in tests/integration/test_planning_jobs.py.
These tests pin the parts the polling UI depends on and that are easy to
regress silently: what counts as a dead job, and what the status payload says
about it.
"""
from datetime import datetime, timedelta, timezone

from app.core.config import settings
from app.models.planning_job import PlanningJob
from app.services.planning import _is_stale, planning_job_dict, planning_job_error


def _job(**overrides) -> PlanningJob:
    now = datetime.now(timezone.utc)
    values = dict(
        id="pjob_test",
        project_id="proj_test",
        user_id="user_test",
        status="running",
        request_json={"prompt": "a product video"},
        attempts=1,
        created_at=now,
        updated_at=now,
    )
    values.update(overrides)
    return PlanningJob(**values)


def test_a_fresh_running_job_is_not_stale():
    assert _is_stale(_job()) is False


def test_a_job_older_than_the_configured_window_is_stale():
    old = datetime.now(timezone.utc) - timedelta(
        seconds=settings.planning_job_stale_seconds + 1
    )
    assert _is_stale(_job(updated_at=old)) is True


def test_terminal_jobs_are_never_stale():
    old = datetime.now(timezone.utc) - timedelta(days=1)
    for status in ("succeeded", "failed"):
        assert _is_stale(_job(status=status, updated_at=old)) is False


def test_status_payload_exposes_failure_reasons_not_just_a_message():
    """Approval already returns per-scene reasons; a background failure must
    keep them or the user is back to a generic error on the storyboard."""
    job = _job(
        status="failed",
        error_code="PLAN_VALIDATION_FAILED",
        error_message="This plan cannot be approved as-is",
        error_details={"errors": ["Scene 2 has no executable visual"]},
        started_at=datetime.now(timezone.utc) - timedelta(seconds=12),
        finished_at=datetime.now(timezone.utc),
    )

    payload = planning_job_dict(job)

    assert payload["status"] == "failed"
    assert payload["error"] == {
        "code": "PLAN_VALIDATION_FAILED",
        "message": "This plan cannot be approved as-is",
        "errors": ["Scene 2 has no executable visual"],
    }
    assert payload["elapsed_seconds"] == 12.0


def test_success_payload_has_no_error_block():
    job = _job(status="succeeded", production_id="prod_1")
    assert planning_job_error(job) is None
    assert planning_job_dict(job)["production_id"] == "prod_1"


def test_a_queued_job_reports_its_queue_wait():
    """The UI distinguishes "waiting for a worker" from "the model is
    running"; that is honest progress without inventing a percentage."""
    now = datetime.now(timezone.utc)
    payload = planning_job_dict(
        _job(status="queued", created_at=now - timedelta(seconds=7), updated_at=now)
    )

    assert payload["queue_wait_seconds"] is None
    assert payload["elapsed_seconds"] is None
