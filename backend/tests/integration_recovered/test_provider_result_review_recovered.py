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
from app.repository.generations import GenerationRepository
from app.scheduler import tasks

pytestmark = pytest.mark.integration


@pytest.mark.asyncio
@pytest.mark.parametrize("result_kind", ["unavailable", "unrecognized"])
async def test_completed_fal_result_failure_opens_durable_review_without_refund(
    db_engine, as_system, monkeypatch, result_kind,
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

    original_list_stuck = GenerationRepository.list_stuck

    async def list_only_this_generation(repository, cutoff, *, cursor=None):
        rows = await original_list_stuck(repository, cutoff, cursor=cursor)
        return [row for row in rows if row.id == generation_id]

    async def _no_cursor():
        # Scheduler cursor state is durable across tests, so start this focused
        # fixture at the beginning of the bounded scan without changing Redis.
        return None, None

    monkeypatch.setattr(tasks, "system_session", test_system_session)
    monkeypatch.setattr(tasks, "_load_stuck_generation_cursor", _no_cursor)
    monkeypatch.setattr(tasks.GenerationRepository, "list_stuck", list_only_this_generation)
    monkeypatch.setattr(settings, "generation_provider", "fal")
    monkeypatch.setattr(tasks.fal_client, "status", lambda _app, _request, **_kwargs: {"status": "COMPLETED"})

    def result(_application, _request):
        if result_kind == "unavailable":
            raise RuntimeError("synthetic provider result outage")
        return {"unsupported_output": {"url": "https://provider.example/output"}}

    monkeypatch.setattr(tasks.fal_client, "result", result)

    first = await tasks.sweep_stuck_generations()
    second = await tasks.sweep_stuck_generations()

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
    assert first == {"stuck": 1, "recovered": 0, "repaired": 0}
    assert second == {"stuck": 1, "recovered": 0, "repaired": 0}
