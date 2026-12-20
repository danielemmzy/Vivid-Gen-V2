"""Cancellation worker state remains separate from generation settlement."""

from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from fal_client.client import FalClientHTTPError

from app.core.constants import GenerationStatus
from app.jobs import cancellation as cancellation_job


class _Session:
    def __init__(self, row):
        self.row = row
        self.commits = 0

    async def commit(self):
        self.commits += 1


class _Repository:
    def __init__(self, session):
        self.session = session

    async def get_for_update(self, generation_id):
        return self.session.row if self.session.row.id == generation_id else None


def _row(provider="fal"):
    return SimpleNamespace(
        id="gen-cancel-job",
        status=GenerationStatus.CANCELLATION_REQUESTED,
        provider_request_id="fal-request-job",
        credits_reserved=90,
        credits_charged=0,
        metadata_json={
            "model_snapshot": {
                "provider": provider,
                "provider_model_id": "fal/pinned-model",
            },
            "cancellation": {"status": "requested"},
        },
    )


def _wire_job(monkeypatch, row, cancel):
    session = _Session(row)

    @asynccontextmanager
    async def open_session():
        yield session

    class _Provider:
        async def cancel(self, provider_model_id, request_id):
            return await cancel(provider_model_id, request_id)

    monkeypatch.setattr(cancellation_job, "system_session", open_session)
    monkeypatch.setattr(cancellation_job, "GenerationRepository", _Repository)
    monkeypatch.setattr(cancellation_job, "FalProvider", _Provider, raising=False)
    monkeypatch.setattr("app.scheduler.tasks._queue_unresolved_cancellation_review", AsyncMock(return_value=True))
    return session


@pytest.mark.asyncio
async def test_provider_cancel_acceptance_does_not_settle_or_refund_credits(monkeypatch):
    calls = []

    async def cancel(provider_model_id, request_id):
        calls.append((provider_model_id, request_id))

    row = _row()
    session = _wire_job(monkeypatch, row, cancel)

    await cancellation_job.cancel_generation_provider({}, row.id)

    assert calls == [("fal/pinned-model", "fal-request-job")]
    assert row.metadata_json["cancellation"]["provider_cancel_status"] == "accepted"
    assert row.credits_reserved == 90
    assert row.credits_charged == 0
    assert row.status == GenerationStatus.CANCELLATION_REQUESTED
    assert session.commits == 2


@pytest.mark.asyncio
async def test_provider_without_cancel_support_keeps_job_and_credits_pending(monkeypatch):
    async def unexpected_call(*_args):
        pytest.fail("unsupported provider was called")

    row = _row(provider="modal")
    session = _wire_job(monkeypatch, row, unexpected_call)

    await cancellation_job.cancel_generation_provider({}, row.id)

    assert row.metadata_json["cancellation"]["provider_cancel_status"] == "unsupported"
    assert row.status == GenerationStatus.CANCELLATION_REQUESTED
    assert row.credits_reserved == 90
    assert session.commits == 1


@pytest.mark.asyncio
async def test_unknown_cancel_outcome_stays_pending_without_blind_remote_replay(monkeypatch):
    async def timeout(*_args):
        raise TimeoutError("provider response timed out")

    row = _row()
    session = _wire_job(monkeypatch, row, timeout)

    with pytest.raises(TimeoutError):
        await cancellation_job.cancel_generation_provider({}, row.id)

    assert row.metadata_json["cancellation"]["provider_cancel_status"] == "unknown"
    assert row.status == GenerationStatus.CANCELLATION_REQUESTED
    assert row.credits_reserved == 90
    assert row.credits_charged == 0
    assert session.commits == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("previous", ["unknown", "requesting"])
async def test_restart_after_uncertain_cancel_does_not_repeat_the_remote_effect(monkeypatch, previous):
    row = _row()
    row.metadata_json["cancellation"]["provider_cancel_status"] = previous

    async def forbidden_repeat(*_args):
        pytest.fail("an uncertain cancellation may already have reached the provider")

    _wire_job(monkeypatch, row, forbidden_repeat)
    await cancellation_job.cancel_generation_provider({}, row.id)
    assert row.metadata_json["cancellation"]["provider_cancel_status"] == "unknown"
    assert row.status == GenerationStatus.CANCELLATION_REQUESTED
    assert row.credits_reserved == 90
    assert row.credits_charged == 0


@pytest.mark.parametrize("status_code", [408, 429, 500, 503])
@pytest.mark.asyncio
async def test_ambiguous_provider_cancel_response_remains_unknown_and_raises(monkeypatch, status_code):
    async def cancel(*_args):
        response = httpx.Response(status_code)
        raise FalClientHTTPError(
            message="provider response is inconclusive",
            status_code=status_code,
            response_headers={},
            response=response,
        )

    row = _row()
    session = _wire_job(monkeypatch, row, cancel)

    with pytest.raises(FalClientHTTPError):
        await cancellation_job.cancel_generation_provider({}, row.id)

    assert row.metadata_json["cancellation"]["provider_cancel_status"] == "unknown"
    assert row.status == GenerationStatus.CANCELLATION_REQUESTED
    assert row.credits_reserved == 90
    assert row.credits_charged == 0
    assert session.commits == 2


@pytest.mark.asyncio
async def test_definitive_provider_cancel_rejection_waits_for_generation_outcome(monkeypatch):
    async def cancel(*_args):
        response = httpx.Response(400)
        raise FalClientHTTPError(
            message="cancellation is no longer available",
            status_code=400,
            response_headers={},
            response=response,
        )

    row = _row()
    session = _wire_job(monkeypatch, row, cancel)

    await cancellation_job.cancel_generation_provider({}, row.id)

    assert row.metadata_json["cancellation"]["provider_cancel_status"] == "rejected"
    assert row.status == GenerationStatus.CANCELLATION_REQUESTED
    assert row.credits_reserved == 90
    assert row.credits_charged == 0
    assert session.commits == 2
