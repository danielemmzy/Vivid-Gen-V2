"""D1 cancellation expiry proof on the dedicated disposable PostgreSQL DB."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import settings
from app.core.constants import CreditTransactionType, GenerationStatus
from app.models.admin_review import AdminReviewCase, AdminReviewEvent
from app.models.generation import Generation
from app.repository.generations import GenerationRepository
from app.scheduler import tasks
from app.services.generation.service import GenerationService
from app.services.providers.registry import _instances

from .conftest import new_id

pytestmark = pytest.mark.integration


async def no_cursor():
    # A shared isolated Redis DB carries the scheduler cursor between tests.
    # Start these targeted fixture tests at the beginning of the scan without
    # writing or deleting shared cursor data.
    return None, None


@pytest.mark.asyncio
async def test_provider_backed_cancellation_enters_admin_review_after_30_minutes(
    db_engine, as_system, monkeypatch,
):
    user_id = new_id("user")
    generation_id = new_id("gen")
    requested_at = datetime.now(UTC) - timedelta(minutes=31)
    async with async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)() as session:
        await as_system(session)
        model_id = (await session.execute(text("SELECT id FROM core.ai_model LIMIT 1"))).scalar_one()
        await session.execute(
            text('INSERT INTO auth."user" (id,name,email,"updatedAt",credits) VALUES (:id,:id,:email,now(),100)'),
            {"id": user_id, "email": f"{user_id}@test.local"},
        )
        session.add(Generation(
            id=generation_id,
            user_id=user_id,
            type="text_to_video",
            status=GenerationStatus.CANCELLATION_REQUESTED,
            model_id=model_id,
            provider_request_id=f"provider-{generation_id}",
            credits_reserved=80,
            credits_charged=0,
            metadata_json={"cancellation": {
                "status": "requested", "source": "user",
                "requested_at": requested_at.isoformat(), "provider_contacted": True,
            }},
            # Keep this fixture in the bounded scheduler scan despite old rows
            # accumulated in the persistent isolated test database.
            created_at=datetime(1900, 1, 1, tzinfo=UTC),
        ))
        await session.commit()

    @asynccontextmanager
    async def test_system_session():
        async with async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)() as session:
            await as_system(session)
            yield session

    monkeypatch.setattr(tasks, "system_session", test_system_session)
    monkeypatch.setattr(tasks, "_load_stuck_generation_cursor", no_cursor)

    class ScopedGenerationRepository(GenerationRepository):
        async def list_stuck(self, cutoff, cursor=None):
            rows = await super().list_stuck(cutoff, cursor=cursor)
            return [row for row in rows if row.id == generation_id]

    monkeypatch.setattr(tasks, "GenerationRepository", ScopedGenerationRepository)
    monkeypatch.setattr(settings, "generation_provider", "fake")
    await tasks.sweep_stuck_generations()
    await tasks.sweep_stuck_generations()

    async with async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)() as session:
        await as_system(session)
        row = await session.get(Generation, generation_id)
        cases = (await session.execute(select(AdminReviewCase).where(
            AdminReviewCase.generation_id == generation_id,
        ))).scalars().all()
        events = (await session.execute(select(AdminReviewEvent).where(
            AdminReviewEvent.case_id == cases[0].id,
        ))).scalars().all()

    assert row.status == GenerationStatus.CANCELLATION_REQUESTED
    assert row.metadata_json["cancellation"]["status"] == "under_review"
    assert row.metadata_json["cancellation"]["admin_review_case_id"] == cases[0].id
    assert len(cases) == 1
    assert cases[0].status == "open"
    assert cases[0].reason == "cancellation_unresolved"
    assert len(events) == 1


@pytest.mark.asyncio
async def test_concurrent_sweeps_settle_expired_unsubmitted_cancellation_once(
    db_engine, as_system, monkeypatch,
):
    user_id = new_id("user")
    async with async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)() as session:
        await as_system(session)
        await session.execute(
            text('INSERT INTO auth."user" (id, name, email, "updatedAt", credits) VALUES (:id, :name, :email, now(), :credits)'),
            {"id": user_id, "name": user_id, "email": f"{user_id}@test.local", "credits": 500},
        )
        await session.commit()

    async def no_enqueue(_generation_id: str) -> None:
        return None

    monkeypatch.setattr(settings, "generation_provider", "fake")
    monkeypatch.setattr("app.jobs.queue.enqueue_generation_submission", no_enqueue)
    _instances.pop("fake", None)

    async with async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)() as session:
        await as_system(session)
        result = await GenerationService(session).create(
            user_id=user_id,
            generation_type="image_to_video",
            model_id="wan-2.2-ti2v-5b-i2v",
            prompt="a lighthouse at dusk",
            input_s3_key="inputs/test/source.png",
            duration_seconds=5,
            resolution="720p",
            aspect_ratio="16:9",
            idempotency_key=f"d1-expiry-{uuid4().hex}",
        )
        await GenerationService(session).cancel(result.id, user_id)

    # Simulate a cancellation whose ARQ job was lost for longer than the
    # approved 60-minute window. The row is old enough for the stuck scan too.
    requested_at = datetime.now(UTC) - timedelta(minutes=61)
    async with async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)() as session:
        await as_system(session)
        row = await session.get(Generation, result.id)
        assert row is not None
        cancellation = dict(row.metadata_json["cancellation"])
        cancellation["requested_at"] = requested_at.isoformat()
        row.metadata_json = {**row.metadata_json, "cancellation": cancellation}
        # Keep the row inside the scheduler's oldest-200 scan when the
        # persistent isolated test database contains fixtures from prior runs.
        row.created_at = datetime(1900, 1, 1, tzinfo=UTC)
        await session.commit()

    @asynccontextmanager
    async def test_system_session():
        async with async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)() as session:
            await as_system(session)
            yield session

    monkeypatch.setattr(tasks, "system_session", test_system_session)
    monkeypatch.setattr(tasks, "_load_stuck_generation_cursor", no_cursor)
    monkeypatch.setattr(settings, "unsubmitted_cancellation_expiry_minutes", 60)

    class TargetGenerationRepository(GenerationRepository):
        async def list_stuck(self, cutoff, cursor=None):
            # The shared disposable test DB may contain old fixtures from other
            # runs; this test scopes the real repository scan to its own row.
            rows = await super().list_stuck(cutoff, cursor=cursor)
            return [candidate for candidate in rows if candidate.id == result.id]

    monkeypatch.setattr(tasks, "GenerationRepository", TargetGenerationRepository)

    first, second = await asyncio.gather(
        tasks.sweep_stuck_generations(),
        tasks.sweep_stuck_generations(),
    )

    async with async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)() as session:
        await as_system(session)
        settled = await session.get(Generation, result.id)
        refunds = int((await session.execute(
            text("SELECT count(*) FROM core.credit_transaction WHERE generation_id = :gid AND type = :type"),
            {"gid": result.id, "type": CreditTransactionType.GENERATION_REFUND},
        )).scalar_one())
        balance = int((await session.execute(
            text('SELECT credits FROM auth."user" WHERE id = :uid'), {"uid": user_id},
        )).scalar_one())

    assert settled is not None
    assert settled.status == GenerationStatus.CANCELLED
    assert settled.metadata_json["cancellation"]["settled_by"] == "reconciliation_sweep"
    assert refunds == 1
    assert balance == 500
    assert first["repaired"] + second["repaired"] == 1
