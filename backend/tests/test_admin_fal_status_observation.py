import pytest
from fal_client.client import Completed, InProgress, Queued

from app.core.exceptions import InvalidGenerationParamsError
from app.routers.admin import _fal_status_observation


@pytest.mark.parametrize(
    "response,expected",
    [
        (Queued(position=2), ("IN_QUEUE", "accepted")),
        (InProgress(logs=None), ("IN_PROGRESS", "processing")),
        (Completed(logs=None, metrics={}), ("COMPLETED", "completed")),
        (
            Completed(logs=None, metrics={}, error="provider failed"),
            ("COMPLETED", "provider_terminal_failure"),
        ),
    ],
)
def test_admin_observation_uses_native_fal_status_contract(response, expected):
    assert _fal_status_observation(response, expected_request_id="fal-request-1") == expected


def test_admin_observation_rejects_a_conflicting_fal_request_identity():
    with pytest.raises(InvalidGenerationParamsError) as error:
        _fal_status_observation(
            {"status": "IN_PROGRESS", "request_id": "different-request"},
            expected_request_id="fal-request-1",
        )

    assert error.value.details["code"] == "PROVIDER_REQUEST_ID_MISMATCH"
