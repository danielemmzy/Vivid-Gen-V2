"""Fal cancellation requests are asynchronous; callback settlement stays authoritative."""

import pytest

from app.services.providers.fal import client as fal_provider_module


@pytest.mark.asyncio
async def test_fal_cancel_forwards_pinned_application_and_request_id(monkeypatch):
    calls = []

    def cancel(application: str, request_id: str) -> None:
        calls.append((application, request_id))

    monkeypatch.setattr(fal_provider_module.fal_client, "cancel", cancel)
    provider = object.__new__(fal_provider_module.FalProvider)

    await provider.cancel("fal/model-pinned-at-approval", "fal-request-123")

    assert calls == [("fal/model-pinned-at-approval", "fal-request-123")]
