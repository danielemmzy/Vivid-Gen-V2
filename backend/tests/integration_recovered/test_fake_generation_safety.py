"""T03 fake-provider safety proof for the existing image-to-video path.

These tests use only the disposable Postgres/Redis configuration documented by
``backend/docker-compose.test.yml``.  The two policy tests intentionally expose
known T05/T06 defects; they must remain red until those tickets are authorized.
"""
from __future__ import annotations

from uuid import uuid4

import pytest
from sqlalchemy import select, text

from app.core.config import settings
from app.core.constants import CreditTransactionType, GenerationStatus
from app.core.exceptions import InvalidGenerationParamsError
from app.models.generation import Generation
from app.services.credits.service import CreditService
from app.services.generation.service import GenerationService
from app.services.providers.fal.catalog import MODELS
from app.services.providers.registry import _instances
from .conftest import new_id

pytestmark = pytest.mark.integration

IMAGE_TO_VIDEO_MODEL = "wan-2.2-ti2v-5b-i2v"


async def _new_user(session, as_system, *, credits: int = 500) -> str:
    user_id = new_id("user")
    await as_system(session)
    await session.execute(
        text('INSERT INTO auth."user" (id, name, email, "updatedAt", credits) VALUES (:id, :name, :email, now(), :credits)'),
        {"id": user_id, "name": user_id, "email": f"{user_id}@test.local", "credits": credits},
    )
    await session.commit()
    return user_id


async def _ledger_count(session, generation_id: str, transaction_type: str) -> int:
    return int((await session.execute(
        text("SELECT count(*) FROM core.credit_transaction WHERE generation_id = :gid AND type = :type"),
        {"gid": generation_id, "type": transaction_type},
    )).scalar_one())


@pytest.fixture(autouse=True)
def fake_provider_mode(monkeypatch):
    monkeypatch.setattr(settings, "generation_provider", "fake")
    _instances.pop("fake", None)

    async def no_scheduled_completion(_request_id: str, _is_video: bool) -> None:
        return None

    monkeypatch.setattr("app.services.providers.fake.client._simulate_completion", no_scheduled_completion)


@pytest.mark.asyncio
async def test_image_to_video_reserves_credits_and_queues_fake_job(db_session, as_system, monkeypatch):
    user_id = await _new_user(db_session, as_system)
    queued: list[str] = []

    async def record_enqueue(generation_id: str) -> None:
        queued.append(generation_id)

    monkeypatch.setattr("app.jobs.queue.enqueue_generation_submission", record_enqueue)
    result = await GenerationService(db_session).create(
        user_id=user_id,
        generation_type="image_to_video",
        model_id=IMAGE_TO_VIDEO_MODEL,
        prompt="a lighthouse at dusk",
        input_s3_key="inputs/test/source.png",
        duration_seconds=5,
        resolution="720p",
        aspect_ratio="16:9",
    )

    assert MODELS[IMAGE_TO_VIDEO_MODEL]["type"] == "image_to_video"
    assert result.status == GenerationStatus.QUEUED
    assert result.model_id == IMAGE_TO_VIDEO_MODEL
    assert result.credits_reserved > 0
    assert queued == [result.id]
    assert await CreditService(db_session).balance(user_id) == 500 - result.credits_reserved
    assert await _ledger_count(db_session, result.id, CreditTransactionType.GENERATION_RESERVATION) == 1
    row = await db_session.get(Generation, result.id)
    snapshot = row.metadata_json
    assert snapshot["model_snapshot"]["provider_model_id"] == MODELS[IMAGE_TO_VIDEO_MODEL]["provider_model_id"]
    assert snapshot["settings_snapshot"]["num_images"] == 1
    assert snapshot["approval_snapshot"]["approved_credits"] == result.credits_reserved


@pytest.mark.asyncio
async def test_fake_submission_records_request_and_duplicate_completion_is_idempotent(
    db_session, as_system, monkeypatch,
):
    user_id = await _new_user(db_session, as_system)
    monkeypatch.setattr("app.services.generation.service.presign_download", lambda _key: "file:///source.png")

    result = await GenerationService(db_session).create(
        user_id=user_id,
        generation_type="image_to_video",
        model_id=IMAGE_TO_VIDEO_MODEL,
        prompt="a lighthouse at dusk",
        input_s3_key="inputs/test/source.png",
        duration_seconds=5,
        resolution="720p",
        aspect_ratio="16:9",
        idempotency_key=f"fake-{uuid4().hex}",
    )

    finalized: list[str] = []

    async def record_finalize(generation_id: str) -> None:
        finalized.append(generation_id)

    # The webhook binds this name at import time (`from app.jobs.queue import
    # enqueue_generation_finalize`), so the patch has to land on the webhook
    # module's symbol — patching app.jobs.queue leaves the real Redis enqueue in
    # place and the assertion below would pass for the wrong reason.
    monkeypatch.setattr("app.webhooks.fal.enqueue_generation_finalize", record_finalize)
    service = GenerationService(db_session)
    await service.submit_queued(result.id)
    await db_session.rollback()
    # Authoritative read: a cached identity-map instance from before the
    # submission would report the pre-submission `queued` state, which is ORM
    # residue, not persisted state.
    row = (
        await db_session.execute(
            select(Generation)
            .where(Generation.id == result.id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    assert row is not None
    assert row.status == GenerationStatus.PROCESSING
    assert row.provider_request_id and row.provider_request_id.startswith("fake_")

    from app.webhooks.fal import handle_fal_webhook

    payload = {
        "request_id": row.provider_request_id,
        "status": "COMPLETED",
        "payload": {"video": {"url": "file:///fake-output.mp4", "content_type": "video/mp4"}},
    }
    first = await handle_fal_webhook(db_session, payload)
    second = await handle_fal_webhook(db_session, payload)
    assert first == {"ok": True, "queued": True}
    assert second == {"ok": True, "idempotent": True}
    await db_session.rollback()
    row = await db_session.get(Generation, result.id)
    assert row.status == GenerationStatus.POSTPROCESSING
    assert finalized == [result.id]


@pytest.mark.asyncio
async def test_webhook_enqueues_finalize_through_the_real_queue_helper(db_session, as_system, monkeypatch):
    """Guards the seam the two tests above patch out.

    Those tests replace `app.webhooks.fal.enqueue_generation_finalize` to avoid
    Redis, which would also hide a webhook that stops calling it. Here the
    webhook's real helper runs; only the pool is faked, so an actual ARQ round
    trip is still needed to prove transport, but the job name/expiry contract
    is asserted without a service dependency.
    """
    user_id = await _new_user(db_session, as_system)
    async def no_submission(_generation_id: str) -> None:
        return None
    monkeypatch.setattr("app.jobs.queue.enqueue_generation_submission", no_submission)
    result = await GenerationService(db_session).create(
        user_id=user_id,
        generation_type="image_to_video",
        model_id=IMAGE_TO_VIDEO_MODEL,
        prompt="a lighthouse at dusk",
        input_s3_key="inputs/test/source.png",
        duration_seconds=5,
        resolution="720p",
        aspect_ratio="16:9",
        idempotency_key=f"queue-seam-{uuid4().hex}",
    )
    service = GenerationService(db_session)
    await service.submit_queued(result.id)
    await db_session.rollback()
    row = await db_session.get(Generation, result.id)

    class FakePool:
        def __init__(self) -> None:
            self.calls: list[tuple[tuple, dict]] = []

        async def enqueue_job(self, *args, **kwargs):
            self.calls.append((args, kwargs))

    pool = FakePool()

    async def fake_get_queue():
        return pool

    monkeypatch.setattr("app.jobs.queue.get_queue", fake_get_queue)

    from app.webhooks.fal import handle_fal_webhook

    payload = {
        "request_id": row.provider_request_id,
        "status": "COMPLETED",
        "payload": {"video": {"url": "file:///seam-output.mp4", "content_type": "video/mp4"}},
    }
    assert await handle_fal_webhook(db_session, payload) == {"ok": True, "queued": True}
    assert pool.calls == [(
        ('finalize_generation', result.id),
        {"_expires": 3600, "_job_id": f"generation-finalize:{result.id}"},
    )]


@pytest.mark.asyncio
async def test_transient_retry_does_not_switch_approved_model(db_session, as_system, monkeypatch):
    """Expected to fail until T05/T06 remove automatic fallback selection."""
    user_id = await _new_user(db_session, as_system)
    monkeypatch.setattr(settings, "max_generation_retry_attempts", 2)
    async def record_enqueue(_generation_id: str) -> None:
        return None

    monkeypatch.setattr("app.jobs.queue.enqueue_generation_submission", record_enqueue)
    result = await GenerationService(db_session).create(
        user_id=user_id,
        generation_type="image_to_video",
        model_id=IMAGE_TO_VIDEO_MODEL,
        prompt="a lighthouse at dusk",
        input_s3_key="inputs/test/source.png",
        duration_seconds=5,
        resolution="720p",
        aspect_ratio="16:9",
        idempotency_key=f"retry-{uuid4().hex}",
    )

    submitted_models: list[str] = []

    async def transient_then_success(*, model, **kwargs):
        submitted_models.append(model["id"])
        if len(submitted_models) == 1:
            raise RuntimeError("temporary provider timeout")
        from app.services.providers.base import ProviderSubmission
        return ProviderSubmission(provider_request_id=f"fake_retry_success_{uuid4().hex}", raw={"fake": True})

    service = GenerationService(db_session)
    monkeypatch.setattr(service, "_submit_to_provider", transient_then_success)
    monkeypatch.setattr("app.services.generation.service._model_specific_validation", lambda *args, **kwargs: None)
    async def alternate_model(*_args, **_kwargs):
        alternate = {**MODELS[IMAGE_TO_VIDEO_MODEL], "id": "alternate-unapproved-model", "provider_model_id": "alternate-endpoint"}
        return [alternate]

    monkeypatch.setattr("app.services.generation.service.select_with_fallback", alternate_model)

    await service.submit_queued(result.id)
    assert submitted_models == [IMAGE_TO_VIDEO_MODEL] * 2


@pytest.mark.asyncio
async def test_ambiguous_submission_holds_reservation_for_reconciliation(db_session, as_system, monkeypatch):
    user_id = await _new_user(db_session, as_system)
    async def no_submission_enqueue(_generation_id: str) -> None:
        return None
    monkeypatch.setattr("app.jobs.queue.enqueue_generation_submission", no_submission_enqueue)
    monkeypatch.setattr(settings, "max_generation_retry_attempts", 2)
    result = await GenerationService(db_session).create(
        user_id=user_id, generation_type="image_to_video", model_id=IMAGE_TO_VIDEO_MODEL,
        prompt="a lighthouse at dusk", input_s3_key="inputs/test/source.png",
        duration_seconds=5, resolution="720p", aspect_ratio="16:9",
        idempotency_key=f"ambiguous-{uuid4().hex}",
    )
    async def always_timeout(**_kwargs):
        raise TimeoutError("provider response timed out")
    service = GenerationService(db_session)
    monkeypatch.setattr(service, "_submit_to_provider", always_timeout)
    with pytest.raises(TimeoutError):
        await service.submit_queued(result.id)
    await db_session.rollback()
    row = await db_session.get(Generation, result.id)
    assert row.status == GenerationStatus.PROCESSING
    assert row.error_code == "PROVIDER_OUTCOME_UNKNOWN"
    assert (row.metadata_json or {}).get("reconciliation", {}).get("status") == "required"
    assert await CreditService(db_session).balance(user_id) == 500 - result.credits_reserved


def test_credit_approval_rejects_even_one_credit_increase():
    row = Generation(
        id="approval-test", user_id="user", type="image_to_video", status=GenerationStatus.QUEUED,
        model_id=IMAGE_TO_VIDEO_MODEL, credits_reserved=10,
        metadata_json={"approval_snapshot": {"version": "v1", "approved_credits": 10}},
    )
    with pytest.raises(InvalidGenerationParamsError):
        GenerationService.assert_credit_approval(row, 11, approval_version="v1")
    GenerationService.assert_credit_approval(row, 10, approval_version="v1")


@pytest.mark.asyncio
async def test_cancel_does_not_refund_before_provider_outcome(db_session, as_system, monkeypatch):
    """Expected to fail until T06 separates cancellation request from settlement."""
    user_id = await _new_user(db_session, as_system)
    queued: list[str] = []
    async def record_enqueue(generation_id: str) -> None:
        queued.append(generation_id)

    monkeypatch.setattr("app.jobs.queue.enqueue_generation_submission", record_enqueue)
    result = await GenerationService(db_session).create(
        user_id=user_id,
        generation_type="image_to_video",
        model_id=IMAGE_TO_VIDEO_MODEL,
        prompt="a lighthouse at dusk",
        input_s3_key="inputs/test/source.png",
        duration_seconds=5,
        resolution="720p",
        aspect_ratio="16:9",
    )

    before = await CreditService(db_session).balance(user_id)
    await GenerationService(db_session).cancel(result.id, user_id)
    await db_session.rollback()
    row = await db_session.get(Generation, result.id)
    assert row.status not in {GenerationStatus.CANCELLED, GenerationStatus.REFUNDED}
    assert await CreditService(db_session).balance(user_id) == before


@pytest.mark.asyncio
async def test_provider_confirmed_cancellation_refunds_once_after_request(db_session, as_system, monkeypatch):
    user_id = await _new_user(db_session, as_system)
    async def no_submission(_generation_id: str) -> None:
        return None
    monkeypatch.setattr("app.jobs.queue.enqueue_generation_submission", no_submission)
    result = await GenerationService(db_session).create(
        user_id=user_id,
        generation_type="image_to_video",
        model_id=IMAGE_TO_VIDEO_MODEL,
        prompt="a lighthouse at dusk",
        input_s3_key="inputs/test/source.png",
        duration_seconds=5,
        resolution="720p",
        aspect_ratio="16:9",
        idempotency_key=f"cancel-confirmed-{uuid4().hex}",
    )
    service = GenerationService(db_session)
    await service.submit_queued(result.id)
    await db_session.rollback()
    row = await db_session.get(Generation, result.id)
    before = await CreditService(db_session).balance(user_id)
    await service.cancel(result.id, user_id)

    from app.webhooks.fal import handle_fal_webhook

    payload = {"request_id": row.provider_request_id, "status": "CANCELLED", "payload": {}}
    first = await handle_fal_webhook(db_session, payload)
    second = await handle_fal_webhook(db_session, payload)
    await db_session.rollback()
    settled = await db_session.get(Generation, result.id)
    assert first == {"ok": True, "cancelled": True}
    assert second == {"ok": True, "idempotent": True}
    assert settled.status == GenerationStatus.CANCELLED
    assert await CreditService(db_session).balance(user_id) == before + result.credits_reserved
    assert await _ledger_count(db_session, result.id, CreditTransactionType.GENERATION_REFUND) == 1


@pytest.mark.asyncio
async def test_completion_after_cancellation_request_remains_authoritative(db_session, as_system, monkeypatch):
    user_id = await _new_user(db_session, as_system)
    async def no_submission(_generation_id: str) -> None:
        return None
    monkeypatch.setattr("app.jobs.queue.enqueue_generation_submission", no_submission)
    result = await GenerationService(db_session).create(
        user_id=user_id,
        generation_type="image_to_video",
        model_id=IMAGE_TO_VIDEO_MODEL,
        prompt="a lighthouse at dusk",
        input_s3_key="inputs/test/source.png",
        duration_seconds=5,
        resolution="720p",
        aspect_ratio="16:9",
        idempotency_key=f"cancel-complete-{uuid4().hex}",
    )
    service = GenerationService(db_session)
    await service.submit_queued(result.id)
    await db_session.rollback()
    row = await db_session.get(Generation, result.id)
    before = await CreditService(db_session).balance(user_id)
    await service.cancel(result.id, user_id)

    from app.webhooks.fal import handle_fal_webhook

    async def record_finalize(_generation_id: str) -> None:
        return None

    monkeypatch.setattr("app.webhooks.fal.enqueue_generation_finalize", record_finalize)
    payload = {
        "request_id": row.provider_request_id,
        "status": "COMPLETED",
        "payload": {"video": {"url": "file:///late-output.mp4", "content_type": "video/mp4"}},
    }
    result_payload = await handle_fal_webhook(db_session, payload)
    await db_session.rollback()
    completed = await db_session.get(Generation, result.id)
    assert result_payload == {"ok": True, "queued": True}
    assert completed.status == GenerationStatus.POSTPROCESSING
    assert await CreditService(db_session).balance(user_id) == before


@pytest.mark.asyncio
async def test_cancel_during_in_flight_submission_records_provider_request(
    db_session, db_engine, as_system, monkeypatch,
):
    """T06 race on the real database: cancel commits while the provider call runs.

    The accepted submission must survive as `provider_request_id`; discarding it
    would make the completion webhook uncorrelatable and let a later settlement
    refund a job that is still running.
    """
    import asyncio

    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    user_id = await _new_user(db_session, as_system)
    monkeypatch.setattr(
        "app.services.generation.service.presign_download", lambda _key: "file:///source.png",
    )

    async def record_enqueue(_generation_id: str) -> None:
        return None

    monkeypatch.setattr("app.jobs.queue.enqueue_generation_submission", record_enqueue)
    result = await GenerationService(db_session).create(
        user_id=user_id,
        generation_type="image_to_video",
        model_id=IMAGE_TO_VIDEO_MODEL,
        prompt="a lighthouse at dusk",
        input_s3_key="inputs/test/source.png",
        duration_seconds=5,
        resolution="720p",
        aspect_ratio="16:9",
        idempotency_key=f"race-{uuid4().hex}",
    )
    await db_session.commit()

    entered = asyncio.Event()
    release = asyncio.Event()
    original_submit = GenerationService._submit_to_provider

    async def gated_submit(self, **kwargs):
        entered.set()
        await release.wait()
        return await original_submit(self, **kwargs)

    monkeypatch.setattr(GenerationService, "_submit_to_provider", gated_submit)

    submission = asyncio.create_task(GenerationService(db_session).submit_queued(result.id))
    await asyncio.wait_for(entered.wait(), timeout=10)

    factory = async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as cancel_session:
        cancelled = await GenerationService(cancel_session).cancel(result.id, user_id)
    assert cancelled.status == GenerationStatus.CANCELLATION_REQUESTED

    release.set()
    await asyncio.wait_for(submission, timeout=20)

    await db_session.rollback()
    row = await db_session.get(Generation, result.id)
    assert row is not None
    assert row.status == GenerationStatus.CANCELLATION_REQUESTED
    assert row.provider_request_id and row.provider_request_id.startswith("fake_")
    assert row.metadata_json["cancellation"]["provider_contacted"] is True
    assert row.metadata_json["cancellation"]["provider_request_id"] == row.provider_request_id
    assert "submission_claim" not in row.metadata_json
    # Only the provider may settle a submitted job, so nothing is refunded here.
    assert await _ledger_count(db_session, result.id, CreditTransactionType.GENERATION_REFUND) == 0
