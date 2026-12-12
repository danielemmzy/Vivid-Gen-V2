from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import settings
from app.core.constants import GenerationStatus
from app.models.admin_review import AdminReviewCase, AdminReviewEvent
from app.models.ai_model import AIModel
from app.models.generation import Generation
from app.scheduler import tasks

pytestmark = pytest.mark.integration


@pytest.mark.asyncio
async def test_completed_fal_result_failure_opens_durable_review_without_refund(
    db_engine, as_system, monkeypatch,
):
    generation_id = "gen_result_review_" + uuid4().hex
    request_id = "fal_result_review_" + uuid4().hex
    user_id = "user_result_review_" + uuid4().hex

    async with async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)() as session:
        await as_system(session)
        model = (await session.execute(select(AIModel).where(AIModel.provider == "fal").limit(1))).scalar_one()
        session.add(Generation(
            id=generation_id,
            user_id=user_id,
            type="text_to_image",
            status=GenerationStatus.PROCESSING,
            model_id=model.id,
            provider_request_id=request_id,
            credits_reserved=17,
            credits_charged=0,
            metadata_json={},
            created_at=datetime(1900, 1, 1, tzinfo=UTC),
        ))
        await session.commit()

    @asynccontextmanager
    async def test_system_session():
        async with async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)() as session:
            await as_system(session)
            yield session

    async def list_only_this_generation(repository, cutoff, cursor=None):
        row = await repository.session.get(Generation, generation_id)
        if row and row.created_at < cutoff and row.status in {
            GenerationStatus.PROCESSING,
            GenerationStatus.POSTPROCESSING,
        }:
            return [row]
        return []

    async def _no_cursor(_session):
        # Start this focused fixture at the beginning without changing the
        # shared durable checkpoint.
        return None

    monkeypatch.setattr(tasks, "system_session", test_system_session)
    monkeypatch.setattr(tasks, "_load_stuck_generation_cursor", _no_cursor)
    monkeypatch.setattr(tasks.GenerationRepository, "list_stuck", list_only_this_generation)
    monkeypatch.setattr(settings, "generation_provider", "fal")
    monkeypatch.setattr(tasks.fal_client, "status", lambda _app, _request, **_kwargs: {"status": "COMPLETED"})

    monkeypatch.setattr(
        tasks.fal_client,
        "result",
        lambda _application, _request: {"unsupported_output": {"url": "https://provider.example/output"}},
    )

    result = await tasks.sweep_stuck_generations()

    async with async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)() as session:
        await as_system(session)
        generation = await session.get(Generation, generation_id)
        cases = (await session.execute(
            select(AdminReviewCase).where(AdminReviewCase.generation_id == generation_id)
        )).scalars().all()
        events = (await session.execute(
            select(AdminReviewEvent).where(AdminReviewEvent.case_id == cases[0].id)
        )).scalars().all()

    assert generation.status == GenerationStatus.PROCESSING
    assert generation.metadata_json["reconciliation"]["status"] == "required"
    assert len(cases) == 1
    assert cases[0].status == "open"
    assert cases[0].reason == "provider_result_unavailable"
    assert len(events) == 1
    assert events[0].action == "case_opened"
    assert result == {"stuck": 1, "recovered": 0, "repaired": 0}


@pytest.mark.asyncio
async def test_lost_callback_result_is_retried_then_adopted_and_finalizer_recovered(
    db_engine, as_system, monkeypatch,
):
    generation_id = "gen_result_retry_" + uuid4().hex
    request_id = "fal_result_retry_" + uuid4().hex
    user_id = "user_result_retry_" + uuid4().hex

    async with async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)() as session:
        await as_system(session)
        model = (await session.execute(select(AIModel).where(AIModel.provider == "fal").limit(1))).scalar_one()
        session.add(Generation(
            id=generation_id,
            user_id=user_id,
            type="text_to_image",
            status=GenerationStatus.PROCESSING,
            model_id=model.id,
            provider_request_id=request_id,
            credits_reserved=17,
            credits_charged=0,
            metadata_json={},
            created_at=datetime(2000, 1, 1, tzinfo=UTC),
        ))
        await session.commit()

    @asynccontextmanager
    async def test_system_session():
        async with async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)() as session:
            await as_system(session)
            yield session

    async def list_only_this_generation(repository, cutoff, cursor=None):
        row = await repository.session.get(Generation, generation_id)
        if row and row.created_at < cutoff and row.status in {
            GenerationStatus.PROCESSING,
            GenerationStatus.POSTPROCESSING,
        }:
            return [row]
        return []

    attempts = 0
    async def enqueue(gid: str) -> None:
        assert gid == generation_id
        calls.append(gid)
        if len(calls) == 1:
            raise RuntimeError("synthetic finalizer acknowledgement loss")

    calls: list[str] = []

    def result(_application, _request):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise RuntimeError("synthetic provider result outage")
        return {"images": [{"url": "https://provider.example/recovered.png", "content_type": "image/png"}]}

    monkeypatch.setattr(tasks, "system_session", test_system_session)
    monkeypatch.setattr(tasks.GenerationRepository, "list_stuck", list_only_this_generation)
    monkeypatch.setattr(settings, "generation_provider", "fal")
    monkeypatch.setattr(settings, "stuck_generation_minutes", 30)
    monkeypatch.setattr(tasks.fal_client, "status", lambda _app, _request, **_kwargs: {"status": "COMPLETED"})
    monkeypatch.setattr(tasks.fal_client, "result", result)
    monkeypatch.setattr(tasks, "enqueue_generation_finalize", enqueue)

    first = await tasks.sweep_stuck_generations()
    async with async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)() as session:
        await as_system(session)
        after_first = await session.get(Generation, generation_id)
        assert after_first.status == GenerationStatus.PROCESSING
        assert after_first.provider_request_id == request_id
        assert after_first.credits_reserved == 17
        assert after_first.credits_charged == 0
        assert "provider_output_url" not in after_first.metadata_json
        assert "reconciliation" not in after_first.metadata_json
        assert (await session.execute(
            select(AdminReviewCase).where(AdminReviewCase.generation_id == generation_id)
        )).scalars().all() == []

    second = await tasks.sweep_stuck_generations()
    async with async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)() as session:
        await as_system(session)
        adopted = await session.get(Generation, generation_id)
        assert adopted.status == GenerationStatus.POSTPROCESSING
        assert adopted.provider_request_id == request_id
        assert adopted.metadata_json["provider_output_url"] == "https://provider.example/recovered.png"
        assert adopted.credits_reserved == 17
        assert adopted.credits_charged == 0

    # The recovery commit precedes queue publication. A later scan recovers
    # the stable finalizer hand-off without polling or adopting another result.
    third = await tasks.sweep_stuck_generations()
    assert attempts == 2
    assert calls == [generation_id, generation_id]
    assert first == {"stuck": 1, "recovered": 0, "repaired": 0}
    assert second == {"stuck": 1, "recovered": 1, "repaired": 0}
    assert third == {"stuck": 1, "recovered": 1, "repaired": 0}
