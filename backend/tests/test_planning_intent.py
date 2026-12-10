import pytest

from app.core.exceptions import IdempotencyConflictError
from app.services.planning import PlanRequest, assert_same_planning_intent


def test_identical_planning_retry_reuses_intent():
    request = PlanRequest(prompt="A product film", duration_seconds=30)
    assert_same_planning_intent(request.model_dump(mode="json"), request)


def test_different_planning_brief_conflicts_instead_of_reusing_job():
    original = PlanRequest(prompt="A product film", duration_seconds=30)
    changed = PlanRequest(prompt="A different film", duration_seconds=30)
    with pytest.raises(IdempotencyConflictError):
        assert_same_planning_intent(original.model_dump(mode="json"), changed)
