"""Submission uncertainty must survive provider adapter exception wrapping."""

import httpx
import pytest

from app.core.exceptions import VividGenError
from app.services.generation.service import _submission_outcome_is_unknown


class ProviderAdapterError(VividGenError):
    pass


def test_wrapped_transport_failure_is_ambiguous():
    wrapped = ProviderAdapterError("provider submission failed")
    wrapped.__cause__ = httpx.ReadError("response connection ended")

    assert _submission_outcome_is_unknown(wrapped)


def test_wrapped_connection_establishment_failure_is_not_ambiguous():
    wrapped = ProviderAdapterError("provider submission failed")
    wrapped.__cause__ = httpx.ConnectError("could not connect")

    assert not _submission_outcome_is_unknown(wrapped)


@pytest.mark.parametrize("status_code", [500, 502, 503])
def test_provider_server_error_response_is_ambiguous(status_code):
    error = ProviderAdapterError("provider server error")
    error.status_code = status_code

    assert _submission_outcome_is_unknown(error)


def test_wrapped_adapter_server_error_is_ambiguous():
    error = ProviderAdapterError("provider request failed")
    error.http_status = 502

    assert _submission_outcome_is_unknown(error)
