"""Normalize Fal status responses without guessing about provider outcomes."""
from dataclasses import dataclass
from typing import Literal

from fal_client.client import Completed, InProgress, Queued


class FalStatusNormalizationError(ValueError):
    """The SDK response shape or status is not one Vivid can safely interpret."""


class FalRequestIdentityError(FalStatusNormalizationError):
    """The request cannot be securely correlated to the expected Fal request."""


@dataclass(frozen=True)
class NormalizedFalStatus:
    status: str
    outcome: Literal[
        "accepted", "processing", "completed", "provider_terminal_failure",
    ]
    request_id: str


def normalize_fal_status(
    response: object, *, expected_request_id: str | None,
) -> NormalizedFalStatus:
    """Convert native Fal SDK status classes and known legacy shapes.

    The native SDK objects do not contain a request identity; their status is
    meaningful only because the caller queried the exact persisted request ID.
    If a response shape does include an identity, it must match that request.
    Unknown classes, status values, or malformed error fields fail closed.
    """
    if not isinstance(expected_request_id, str) or not expected_request_id.strip():
        raise FalRequestIdentityError("An expected Fal request ID is required")
    expected_request_id = expected_request_id.strip()

    response_id = _response_request_id(response)
    if response_id is not None and response_id != expected_request_id:
        raise FalRequestIdentityError("Fal returned a different request identity")

    if isinstance(response, Queued):
        return NormalizedFalStatus("IN_QUEUE", "accepted", expected_request_id)
    if isinstance(response, InProgress):
        return NormalizedFalStatus("IN_PROGRESS", "processing", expected_request_id)
    if isinstance(response, Completed):
        _validate_completed_fields(response.error, response.error_type)
        outcome = (
            "provider_terminal_failure"
            if response.error or response.error_type
            else "completed"
        )
        return NormalizedFalStatus("COMPLETED", outcome, expected_request_id)

    status, error, error_type = _legacy_fields(response)
    normalized = status.upper()
    if normalized in {"IN_QUEUE", "QUEUED"}:
        return NormalizedFalStatus("IN_QUEUE", "accepted", expected_request_id)
    if normalized in {"IN_PROGRESS", "PROCESSING"}:
        return NormalizedFalStatus("IN_PROGRESS", "processing", expected_request_id)
    if normalized == "COMPLETED":
        _validate_completed_fields(error, error_type)
        outcome = "provider_terminal_failure" if error or error_type else "completed"
        return NormalizedFalStatus("COMPLETED", outcome, expected_request_id)
    if normalized in {"ERROR", "CANCELLED", "CANCELED"}:
        return NormalizedFalStatus(normalized, "provider_terminal_failure", expected_request_id)
    raise FalStatusNormalizationError("Fal returned an unsupported status shape")


def _response_request_id(response: object) -> str | None:
    if isinstance(response, dict):
        raw = response.get("request_id", response.get("requestId"))
    else:
        raw = getattr(response, "request_id", None)
    if raw is None:
        return None
    if not isinstance(raw, str) or not raw.strip():
        raise FalRequestIdentityError("Fal returned a malformed request identity")
    return raw.strip()


def _legacy_fields(response: object) -> tuple[str, object, object]:
    if isinstance(response, dict):
        status = response.get("status")
        error = response.get("error")
        error_type = response.get("error_type")
    else:
        status = getattr(response, "status", None)
        error = getattr(response, "error", None)
        error_type = getattr(response, "error_type", None)
    if hasattr(status, "value"):
        status = status.value
    if not isinstance(status, str) or not status.strip():
        raise FalStatusNormalizationError("Fal returned a malformed status response")
    return status.strip(), error, error_type


def _validate_completed_fields(error: object, error_type: object) -> None:
    if error is not None and not isinstance(error, str):
        raise FalStatusNormalizationError("Fal returned malformed completion error data")
    if error_type is not None and not isinstance(error_type, str):
        raise FalStatusNormalizationError("Fal returned malformed completion error data")
