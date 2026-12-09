"""Fal submission retries must never hide an uncertain provider outcome."""

import httpx
import pytest

from app.core.exceptions import ProviderOutcomeUnknownError
from app.services.providers.fal import client as fal_provider_module


@pytest.mark.asyncio
async def test_fal_adapter_propagates_timeout_without_retrying(monkeypatch):
    calls = 0

    def timeout(*_args, **_kwargs):
        nonlocal calls
        calls += 1
        raise TimeoutError("provider response timed out")

    monkeypatch.setattr(fal_provider_module.fal_client, "submit", timeout)
    provider = object.__new__(fal_provider_module.FalProvider)

    with pytest.raises(ProviderOutcomeUnknownError, match="Fal did not confirm") as raised:
        await provider._submit("fal/model", {"prompt": "test"})

    assert isinstance(raised.value.__cause__, TimeoutError)
    assert calls == 1


@pytest.mark.asyncio
async def test_fal_adapter_preserves_safe_connect_error_for_caller_policy(monkeypatch):
    failure = httpx.ConnectError("connection was not established")
    monkeypatch.setattr(fal_provider_module.fal_client, "submit", lambda *_args, **_kwargs: (_ for _ in ()).throw(failure))
    provider = object.__new__(fal_provider_module.FalProvider)

    with pytest.raises(httpx.ConnectError) as raised:
        await provider._submit("fal/model", {"prompt": "test"})

    assert raised.value is failure


def test_fal_sdk_internal_retries_are_disabled_for_submissions():
    import fal_client.client as fal_sdk_client

    assert fal_sdk_client.MAX_ATTEMPTS == 1


@pytest.mark.asyncio
async def test_fal_timeout_is_marked_unknown_and_keeps_sdk_request_id(monkeypatch):
    class TimeoutWithRequestId(TimeoutError):
        request_id = "fal-request-known"

    def timeout(*_args, **_kwargs):
        raise TimeoutWithRequestId("request timed out after queue acceptance")

    monkeypatch.setattr(fal_provider_module.fal_client, "submit", timeout)
    provider = object.__new__(fal_provider_module.FalProvider)

    with pytest.raises(ProviderOutcomeUnknownError) as raised:
        await provider._submit("fal/model", {"prompt": "test"})

    assert raised.value.request_id == "fal-request-known"


@pytest.mark.asyncio
async def test_fal_http_408_is_ambiguous_but_client_rejection_is_not(monkeypatch):
    import fal_client.client as fal_sdk_client

    request = httpx.Request("POST", "https://queue.fal.run/fal/model")
    response = httpx.Response(408, request=request)
    timeout = fal_sdk_client.FalClientHTTPError(
        "request timed out", 408, {}, response=response,
    )
    monkeypatch.setattr(
        fal_provider_module.fal_client, "submit",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(timeout),
    )
    provider = object.__new__(fal_provider_module.FalProvider)

    with pytest.raises(ProviderOutcomeUnknownError):
        await provider._submit("fal/model", {"prompt": "test"})
