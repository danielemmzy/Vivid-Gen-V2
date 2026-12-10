from types import SimpleNamespace

from app.routers.productions import _production_dict, _task_dict

SENSITIVE_SENTINEL = "API_KEY=private-sentinel provider trace stack frame"


def test_production_summary_hides_internal_error_details():
    payload = _production_dict(
        SimpleNamespace(
            id="production-1",
            project_id="project-1",
            status="failed",
            planning_status="completed",
            execution_status="failed",
            production_type="storyboard",
            plan_version=1,
            error=SENSITIVE_SENTINEL,
            started_at=None,
            completed_at=None,
            cancelled_at=None,
            created_at=None,
        )
    )

    assert SENSITIVE_SENTINEL not in str(payload)
    assert payload["error"] is not None


def test_production_task_hides_internal_error_details():
    payload = _task_dict(
        SimpleNamespace(
            id="task-1",
            type="scene",
            scene_number=1,
            status="failed",
            shot_id="shot-1",
            render_job_id=None,
            error=SENSITIVE_SENTINEL,
            output_json=None,
            started_at=None,
            completed_at=None,
        )
    )

    assert SENSITIVE_SENTINEL not in str(payload)
    assert payload["error"] is not None
