"""Credit-first entitlement and billing integration coverage.

Product contract under test (see app/services/entitlements.py):

* credits pay for generation — an exhausted monthly video allowance never
  blocks a user who can pay;
* a subscription unlocks premium models/features, and auto-routing must never
  silently hand a free user a premium model;
* concurrency stays an infrastructure guard;
* reservations are taken atomically and refunded exactly once on failure.

Run against the disposable database:

    docker compose -f docker-compose.test.yml -p vividgen-test up -d
    ... alembic upgrade head ...
    TEST_DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:55432/vividgen_test \\
      REDIS_URL=redis://localhost:56379/0 pytest tests/integration_recovered -m integration
"""
from datetime import datetime, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import settings
from app.core.constants import CreditTransactionType
from app.core.exceptions import InsufficientCreditsError, ProviderSubmissionError
from app.models.generation import Generation
from app.models.project import Project
from app.models.user_entitlement import UserEntitlement
from app.orchestration.model_router import RoutingRequest, select_with_fallback
from app.services.credits.service import CreditService
from app.services.entitlements import (
    EntitlementDenied,
    enforce_generation_entitlement,
    enforce_project_entitlement,
    get_monthly_usage,
    get_user_entitlement,
    require_model_access,
)
from app.services.generation.service import GenerationService
from app.services.providers.fal.catalog import MODELS
from .conftest import new_id

pytestmark = pytest.mark.integration

# Enabled, non-premium video models — the ones a Free user may pay for.
BASIC_T2V = MODELS["wan-2.2-ti2v-5b"]
PREMIUM_T2V = MODELS["kling-2.5-turbo-pro"]


async def _new_user(session, as_system, *, credits: int = 1000, plan_key: str | None = None) -> str:
    user_id = new_id("user")
    await as_system(session)
    await session.execute(
        text('INSERT INTO auth."user" (id, name, email, "updatedAt", credits) VALUES (:id, :name, :email, now(), :credits)'),
        {"id": user_id, "name": user_id, "email": f"{user_id}@test.local", "credits": credits},
    )
    if plan_key:
        session.add(UserEntitlement(user_id=user_id, plan_key=plan_key))
    await session.commit()
    return user_id


def _factory(db_engine):
    return async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)


async def _balance(engine, as_system, user_id: str) -> int:
    async with _factory(engine)() as session:
        await as_system(session)
        return await CreditService(session).balance(user_id)


async def _ledger_count(engine, as_system, generation_id: str, txn_type: str) -> int:
    async with _factory(engine)() as session:
        await as_system(session)
        return int((await session.execute(
            text("SELECT count(*) FROM core.credit_transaction WHERE generation_id = :gid AND type = :type"),
            {"gid": generation_id, "type": txn_type},
        )).scalar_one())


@pytest.mark.asyncio
async def test_exhausted_monthly_allowance_does_not_block_a_user_who_can_pay(db_session, as_system):
    user_id = await _new_user(db_session, as_system, credits=100_000)
    entitlement = await get_user_entitlement(db_session, user_id)

    # Record far more video this month than the Free allowance (analytics only).
    db_session.add(Project(
        id=new_id("proj"), user_id=user_id, title="Already delivered",
        status="ready", aspect_ratio="16:9", resolution="1080p",
        output_duration_seconds=600, completed_at=datetime.now(timezone.utc),
    ))
    await db_session.commit()

    usage = await get_monthly_usage(db_session, user_id)
    assert usage["video_seconds_used"] >= 600
    assert usage["video_seconds_used"] > entitlement["monthly_video_seconds"]

    # Previously denied with PLAN_ENTITLEMENT_REQUIRED regardless of credits.
    await enforce_project_entitlement(db_session, user_id, 30)
    await enforce_generation_entitlement(db_session, user_id, 5, model=BASIC_T2V)

    # The per-item plan cap is still a real limit (not a monthly allowance).
    with pytest.raises(EntitlementDenied) as denied:
        await enforce_project_entitlement(
            db_session, user_id, entitlement["max_project_duration_seconds"] + 1,
        )
    assert denied.value.details["limit"] == entitlement["max_project_duration_seconds"]


@pytest.mark.asyncio
async def test_premium_models_require_a_subscription(db_session, as_system):
    free_user = await _new_user(db_session, as_system)
    with pytest.raises(EntitlementDenied) as denied:
        await require_model_access(db_session, free_user, PREMIUM_T2V)
    assert denied.value.code == "PLAN_ENTITLEMENT_REQUIRED"
    assert denied.value.details["required_plan"] == "creator"

    with pytest.raises(EntitlementDenied):
        await enforce_generation_entitlement(db_session, free_user, 5, model=PREMIUM_T2V)

    # Basic models stay available to a Free user who can pay.
    await require_model_access(db_session, free_user, BASIC_T2V)

    creator = await _new_user(db_session, as_system, plan_key="creator")
    await require_model_access(db_session, creator, PREMIUM_T2V)


@pytest.mark.asyncio
async def test_auto_routing_never_selects_a_premium_model_for_a_free_plan(db_session):
    premium_ids = {m["id"] for m in MODELS.values() if m.get("quality_tier") == "premium"}
    chain = await select_with_fallback(
        db_session, RoutingRequest(capability="text_to_video", quality_mode="high", entitled_premium=False),
    )
    assert chain, "a non-premium text_to_video route should exist"
    assert all(model["id"] not in premium_ids for model in chain)

    entitled = await select_with_fallback(
        db_session, RoutingRequest(capability="text_to_video", quality_mode="high", entitled_premium=True),
    )
    assert entitled  # genuinely entitled plans keep the full candidate pool


@pytest.mark.asyncio
async def test_create_reserves_credits_and_queues_the_job(db_session, as_system, monkeypatch):
    monkeypatch.setattr(settings, "generation_provider", "fake")
    user_id = await _new_user(db_session, as_system, credits=500)
    queued: list[str] = []

    async def fake_enqueue(generation_id: str) -> None:
        queued.append(generation_id)

    monkeypatch.setattr("app.jobs.queue.enqueue_generation_submission", fake_enqueue)

    result = await GenerationService(db_session).create(
        user_id=user_id, generation_type="text_to_video", model_id=BASIC_T2V["id"],
        prompt="a lighthouse at dusk", duration_seconds=5, resolution="720p", aspect_ratio="16:9",
    )

    assert result.status == "queued"
    assert result.credits_reserved > 0
    assert await CreditService(db_session).balance(user_id) == 500 - result.credits_reserved
    assert queued == [result.id]
    assert int((await db_session.execute(
        text("SELECT count(*) FROM core.credit_transaction WHERE generation_id = :gid AND type = :type"),
        {"gid": result.id, "type": CreditTransactionType.GENERATION_RESERVATION},
    )).scalar_one()) == 1


@pytest.mark.asyncio
async def test_queue_acknowledgement_loss_keeps_reservation_for_reconciliation(db_session, as_system, monkeypatch):
    monkeypatch.setattr(settings, "generation_provider", "fake")
    user_id = await _new_user(db_session, as_system, credits=500)

    async def broken_enqueue(_generation_id: str) -> None:
        raise RuntimeError("redis unavailable")

    monkeypatch.setattr("app.jobs.queue.enqueue_generation_submission", broken_enqueue)

    with pytest.raises(ProviderSubmissionError) as failed:
        await GenerationService(db_session).create(
            user_id=user_id, generation_type="text_to_video", model_id=BASIC_T2V["id"],
            prompt="a lighthouse at dusk", duration_seconds=5, resolution="720p", aspect_ratio="16:9",
        )

    generation_id = failed.value.details["generation_id"]
    await db_session.rollback()
    row = await db_session.get(Generation, generation_id)
    assert await CreditService(db_session).balance(user_id) == 500 - row.credits_reserved
    assert row.status == "queued"
    assert row.metadata_json["queue_handoff"]["status"] == "uncertain"
    assert int((await db_session.execute(
        text("SELECT count(*) FROM core.credit_transaction WHERE generation_id = :gid AND type = :type"),
        {"gid": generation_id, "type": CreditTransactionType.GENERATION_RESERVATION},
    )).scalar_one()) == 1
    assert int((await db_session.execute(
        text("SELECT count(*) FROM core.credit_transaction WHERE generation_id = :gid AND type = :type"),
        {"gid": generation_id, "type": CreditTransactionType.GENERATION_REFUND},
    )).scalar_one()) == 0


@pytest.mark.asyncio
async def test_insufficient_credits_leave_no_generation_behind(db_session, as_system, monkeypatch):
    monkeypatch.setattr(settings, "generation_provider", "fake")
    user_id = await _new_user(db_session, as_system, credits=1)

    with pytest.raises(InsufficientCreditsError):
        await GenerationService(db_session).create(
            user_id=user_id, generation_type="text_to_video", model_id=BASIC_T2V["id"],
            prompt="a lighthouse at dusk", duration_seconds=5, resolution="720p", aspect_ratio="16:9",
        )
    await db_session.rollback()

    assert int((await db_session.execute(
        text("SELECT count(*) FROM core.generation WHERE user_id = :uid"), {"uid": user_id},
    )).scalar_one()) == 0
    assert await CreditService(db_session).balance(user_id) == 1


@pytest.mark.asyncio
async def test_duplicate_provider_error_refunds_exactly_once(db_engine, as_system, monkeypatch):
    monkeypatch.setattr(settings, "generation_provider", "fake")
    user_id, generation_id = new_id("user"), new_id("gen")
    factory = _factory(db_engine)

    async with factory() as session:
        await as_system(session)
        await session.execute(
            text('INSERT INTO auth."user" (id, name, email, "updatedAt", credits) VALUES (:id, :name, :email, now(), 60)'),
            {"id": user_id, "name": user_id, "email": f"{user_id}@test.local"},
        )
        await session.execute(text(
            "INSERT INTO core.ai_model (id, provider, provider_model_id, name, generation_type, pricing_unit, provider_price_usd) "
            "VALUES (:id, 'fal', :id, 'Recovered', 'text_to_video', 'second', 0.05) ON CONFLICT (id) DO NOTHING"
        ), {"id": BASIC_T2V["id"]})
        await session.execute(text(
            "INSERT INTO core.generation (id, user_id, type, status, model_id, estimated_provider_cost_usd, credits_reserved) "
            "VALUES (:gid, :uid, 'text_to_video', 'processing', :model, 0.3, 40)"
        ), {"gid": generation_id, "uid": user_id, "model": BASIC_T2V["id"]})
        await session.commit()

    for _ in range(2):  # a retried provider callback must not refund twice
        async with factory() as session:
            await as_system(session)
            service = GenerationService(session)
            row = await service.generations.get_for_update(generation_id)
            await service.handle_provider_error(row, error_message="invalid prompt", status_code=400)
            await session.commit()

    assert await _balance(db_engine, as_system, user_id) == 100
    assert await _ledger_count(db_engine, as_system, generation_id, CreditTransactionType.GENERATION_REFUND) == 1


@pytest.mark.asyncio
async def test_credit_purchase_is_granted_once_per_external_reference(db_engine, as_system):
    user_id = new_id("user")
    factory = _factory(db_engine)

    async with factory() as session:
        await as_system(session)
        await session.execute(
            text('INSERT INTO auth."user" (id, name, email, "updatedAt", credits) VALUES (:id, :name, :email, now(), 0)'),
            {"id": user_id, "name": user_id, "email": f"{user_id}@test.local"},
        )
        await session.commit()

    balance, newly_granted = 0, False
    reference = f"polar-order-{new_id('ref')}"  # unique per run; identical across the retry below
    for _ in range(2):  # webhook retry of the same Polar order
        async with factory() as session:
            await as_system(session)
            balance, newly_granted = await CreditService(session).grant_purchase_once(
                user_id, 100, "Starter credit pack", reference,
            )
            await session.commit()

    assert newly_granted is False
    assert balance == 100
    assert await _balance(db_engine, as_system, user_id) == 100
    async with factory() as session:
        await as_system(session)
        assert int((await session.execute(text(
            "SELECT count(*) FROM core.credit_transaction WHERE user_id = :uid AND type = :type AND external_reference = :ref"
        ), {"uid": user_id, "type": CreditTransactionType.PURCHASE, "ref": reference})).scalar_one()) == 1
