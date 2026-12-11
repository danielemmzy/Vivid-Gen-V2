"""Contract tests use the native response classes from the installed Fal SDK."""
from types import SimpleNamespace

import pytest
from fal_client.client import Completed, InProgress, Queued

from app.services.providers.fal.status import (
    FalRequestIdentityError,
    FalStatusNormalizationError,
    normalize_fal_status,
)


def test_native_queued_response_is_accepted_and_bound_to_requested_identity():
    observation = normalize_fal_status(Queued(position=3), expected_request_id="fal-123")

    assert observation.status == "IN_QUEUE"
    assert observation.outcome == "accepted"
    assert observation.request_id == "fal-123"


def test_native_in_progress_response_is_processing():
    observation = normalize_fal_status(InProgress(logs=None), expected_request_id="fal-123")

    assert observation.status == "IN_PROGRESS"
    assert observation.outcome == "processing"


def test_native_completed_response_without_errors_is_successful_completion():
    observation = normalize_fal_status(
        Completed(logs=None, metrics={}), expected_request_id="fal-123",
    )

    assert observation.status == "COMPLETED"
    assert observation.outcome == "completed"


@pytest.mark.parametrize("error_fields", [
    {"error": "provider failed"},
    {"error_type": "inference_error"},
])
def test_native_completed_response_with_error_is_terminal_failure(error_fields):
    observation = normalize_fal_status(
        Completed(logs=None, metrics={}, **error_fields), expected_request_id="fal-123",
    )

    assert observation.status == "COMPLETED"
    assert observation.outcome == "provider_terminal_failure"


@pytest.mark.parametrize("status", ["CANCELLED", "CANCELED", "ERROR"])
def test_explicit_cancel_or_error_status_is_terminal_failure(status):
    observation = normalize_fal_status(
        {"status": status, "request_id": "fal-123"}, expected_request_id="fal-123",
    )

    assert observation.status == status
    assert observation.outcome == "provider_terminal_failure"


def test_response_identity_mismatch_is_rejected():
    with pytest.raises(FalRequestIdentityError):
        normalize_fal_status(
            {"status": "IN_PROGRESS", "request_id": "fal-other"},
            expected_request_id="fal-123",
        )


@pytest.mark.parametrize("expected_request_id", [None, "", "   "])
def test_missing_request_identity_fails_closed(expected_request_id):
    with pytest.raises(FalRequestIdentityError):
        normalize_fal_status(Queued(position=1), expected_request_id=expected_request_id)


@pytest.mark.parametrize("response", [
    object(),
    SimpleNamespace(status="MYSTERY"),
    {"status": "COMPLETED", "error": {"secret": "provider diagnostic"}},
])
def test_unknown_or_malformed_status_shapes_fail_closed(response):
    with pytest.raises(FalStatusNormalizationError):
        normalize_fal_status(response, expected_request_id="fal-123")
