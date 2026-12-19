import pytest

from app.services.admin.provider_outcome_evidence import has_verified_provider_outcome


@pytest.mark.parametrize(
    "evidence,request_id,model_id,expected",
    [
        (None, "provider-1", "model-1", False),
        ({"note": "provider confirmed"}, "provider-1", "model-1", False),
        (
            {
                "verified_provider_observation": {
                    "verification": "provider_adapter_authenticated",
                    "provider": "fal",
                    "provider_request_id": "other-request",
                    "model_id": "model-1",
                    "outcome": "accepted",
                }
            },
            "provider-1",
            "model-1",
            False,
        ),
        (
            {
                "verified_provider_observation": {
                    "verification": "provider_adapter_authenticated",
                    "provider": "fal",
                    "provider_request_id": "provider-1",
                    "model_id": "other-model",
                    "outcome": "accepted",
                }
            },
            "provider-1",
            "model-1",
            False,
        ),
        (
            {
                "verified_provider_observation": {
                    "verification": "provider_adapter_authenticated",
                    "provider": "fal",
                    "provider_request_id": "provider-1",
                    "model_id": "model-1",
                    "outcome": "accepted",
                    "attempt_id": "attempt-1",
                    "attempt_number": 1,
                }
            },
            "provider-1",
            "model-1",
            True,
        ),
    ],
)
def test_provider_outcome_requires_adapter_verified_request_and_model(
    evidence,
    request_id,
    model_id,
    expected,
):
    assert (
        has_verified_provider_outcome(
            evidence,
            decision="provider_accepted",
            provider_request_id=request_id,
            model_id=model_id,
            current_attempt_id="attempt-1",
            current_attempt_number=1,
        )
        is expected
    )


def test_provider_outcome_requires_current_provider_model_snapshot():
    evidence = {
        "verified_provider_observation": {
            "verification": "provider_adapter_authenticated",
            "provider": "fal",
            "provider_request_id": "provider-1",
            "model_id": "model-1",
            "provider_model_id": "provider/model-v1",
            "attempt_id": "attempt-1",
            "attempt_number": 1,
            "outcome": "processing",
        }
    }

    assert has_verified_provider_outcome(
        evidence,
        decision="provider_accepted",
        provider_request_id="provider-1",
        model_id="model-1",
        provider_model_id="provider/model-v1",
        current_attempt_id="attempt-1",
        current_attempt_number=1,
    )
    assert not has_verified_provider_outcome(
        evidence,
        decision="provider_accepted",
        provider_request_id="provider-1",
        model_id="model-1",
        provider_model_id="provider/model-v2",
        current_attempt_id="attempt-1",
        current_attempt_number=1,
    )


def test_completed_status_alone_cannot_resolve_without_saved_output():
    evidence = {"verified_provider_observation": {
        "verification": "provider_adapter_authenticated",
        "provider": "fal",
        "provider_request_id": "provider-1",
        "model_id": "model-1",
        "provider_model_id": "provider/model-v1",
        "outcome": "completed",
    }}
    assert not has_verified_provider_outcome(
        evidence,
        decision="provider_accepted",
        provider_request_id="provider-1",
        model_id="model-1",
        provider_model_id="provider/model-v1",
        current_attempt_id="attempt-1",
        current_attempt_number=1,
    )


def test_provider_observation_must_match_the_current_attempt_identity():
    evidence = {
        "verified_provider_observation": {
            "verification": "provider_adapter_authenticated",
            "provider": "fal",
            "provider_request_id": "provider-1",
            "model_id": "model-1",
            "provider_model_id": "provider/model-v1",
            "attempt_id": "attempt-4",
            "attempt_number": 4,
            "outcome": "processing",
        }
    }

    assert not has_verified_provider_outcome(
        evidence,
        decision="provider_accepted",
        provider_request_id="provider-1",
        model_id="model-1",
        provider_model_id="provider/model-v1",
        current_attempt_id="attempt-5",
        current_attempt_number=5,
    )
