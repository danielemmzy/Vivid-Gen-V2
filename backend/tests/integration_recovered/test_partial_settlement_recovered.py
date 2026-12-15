"""Database proof for partial-production refund holds and exact-once settlement."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.constants import CreditTransactionType
from app.core.exceptions import InvalidGenerationParamsError
from app.jobs.cleanup import process_due_production_settlements
from app.models.credit import CreditTransaction
from app.models.generation import Generation
from app.models.production import Production
from app.models.production_budget import ProductionBudget, ProductionBudgetLedger
from app.models.production_settlement import ProductionSettlementCase, ProductionSettlementEvent
from app.models.production_task import ProductionTask
from app.models.project import Project, Shot
from app.services.credits.corrections import CreditCorrectionService
from app.services.production.settlement_service import (
    open_partial_settlement_case,
    request_full_refund,
)

from .conftest import new_id

pytestmark = pytest.mark.integration


def _factory(engine):
    return async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


async def _seed_partial_production(db_engine, as_system):
    user_id = new_id("user")
    project_id, production_id = new_id("proj"), new_id("prod")
    shot_id, generation_id = new_id("shot"), new_id("gen")
    async with _factory(db_engine)() as session:
        await as_system(session)
        model_id = (await session.execute(text("SELECT id FROM core.ai_model LIMIT 1"))).scalar_one_or_none()
        if not model_id:
            pytest.skip("Test database has no AI model seed")
        await session.execute(
            text('INSERT INTO auth."user" (id,name,email,"updatedAt",credits) VALUES (:id,:id,:email,now(),40)'),
            {"id": user_id, "email": f"{user_id}@settlement.test"},
        )
        project = Project(
            id=project_id, user_id=user_id, title="Partial settlement", status="failed",
            aspect_ratio="16:9", resolution="720p",
        )
        session.add(project)
        await session.flush()
        production = Production(
            id=production_id, project_id=project_id, user_id=user_id,
            status="running", execution_status="running", error="Scene 2 failed",
        )
        session.add(production)
        await session.flush()
        shot = Shot(
            id=shot_id, project_id=project_id, production_id=production_id, order_index=0,
            scene_number=1, status="completed", prompt="Scene one",
            duration_seconds=5, model_id=model_id,
        )
        session.add(shot)
        await session.flush()
        session.add_all([
            ProductionTask(
                id=new_id("task"), production_id=production_id, project_id=project_id,
                user_id=user_id, type="scene", scene_number=1, status="completed", shot_id=shot_id,
            ),
            ProductionTask(
                id=new_id("task"), production_id=production_id, project_id=project_id,
                user_id=user_id, type="scene", scene_number=2, status="failed", error="provider failed",
            ),
            Generation(
                id=generation_id, user_id=user_id, type="text_to_video", status="completed",
                model_id=model_id, production_id=production_id, project_id=project_id, shot_id=shot_id,
                output_s3_key=f"generations/{user_id}/scene-one.mp4", credits_reserved=60,
                credits_charged=60, estimated_provider_cost_usd=0.1,
            ),
            ProductionBudget(
                id=new_id("budget"), production_id=production_id, project_id=project_id,
                user_id=user_id, estimated_credits=100, reserved_credits=100,
                consumed_credits=60, status="failed",
            ),
        ])
        await session.flush()
        session.add(CreditTransaction(
            id=new_id("credit"), user_id=user_id, generation_id=generation_id,
            type=CreditTransactionType.GENERATION_RESERVATION, amount=-60,
            balance_before=100, balance_after=40, description="Original production reservation",
        ))
        await session.commit()
    return user_id, production_id, generation_id


@pytest.mark.asyncio
async def test_partial_failure_persists_refund_only_offer_and_frozen_charge_snapshot(db_engine, as_system):
    user_id, production_id, generation_id = await _seed_partial_production(db_engine, as_system)
    async with _factory(db_engine)() as session:
        await as_system(session)
        case = await open_partial_settlement_case(session, production_id=production_id)
        await session.commit()
        assert case is not None
        assert case.user_id == user_id
        assert case.status == "awaiting_user_choice"
        assert case.original_quote_credits == 100
        assert case.charged_credits == 60
        assert case.charge_snapshot_json == [{"generation_id": generation_id, "credits": 60}]
        assert case.usable_outputs_json[0]["scene_number"] == 1
        assert case.quote_snapshot_json["partial_quote_available"] is False
        assert case.prompt_saved_at < case.response_deadline <= case.prompt_saved_at + timedelta(days=7)


@pytest.mark.asyncio
async def test_failed_production_finalization_opens_case_in_same_terminal_flow(db_engine, as_system):
    user_id, production_id, _ = await _seed_partial_production(db_engine, as_system)
    from app.orchestration.scheduler import _maybe_finalize_production

    async with _factory(db_engine)() as session:
        await as_system(session)
        await _maybe_finalize_production(session, production_id, failed=True, error="Scene 2 failed")

    async with _factory(db_engine)() as session:
        await as_system(session)
        production = await session.get(Production, production_id)
        case = (await session.execute(select(ProductionSettlementCase).where(
            ProductionSettlementCase.production_id == production_id,
        ))).scalar_one_or_none()
    assert production.status == "failed"
    assert case is not None
    assert case.user_id == user_id
    assert case.status == "awaiting_user_choice"


@pytest.mark.asyncio
async def test_user_full_refund_reverses_production_charge_once_and_keeps_output_record(db_engine, as_system):
    user_id, production_id, generation_id = await _seed_partial_production(db_engine, as_system)
    async with _factory(db_engine)() as session:
        await as_system(session)
        case = await open_partial_settlement_case(session, production_id=production_id)
        await session.commit()
        case_id = case.id

    for _ in range(2):
        async with _factory(db_engine)() as session:
            await as_system(session)
            await request_full_refund(session, case_id=case_id, user_id=user_id)

    async with _factory(db_engine)() as session:
        await as_system(session)
        stored = await session.get(ProductionSettlementCase, case_id)
        balance = (await session.execute(
            text('SELECT credits FROM auth."user" WHERE id=:uid'), {"uid": user_id},
        )).scalar_one()
        refunds = (await session.execute(
            select(CreditTransaction).where(
                CreditTransaction.generation_id == generation_id,
                CreditTransaction.user_id == user_id,
                CreditTransaction.type == CreditTransactionType.GENERATION_REFUND,
            )
        )).scalars().all()
        output_generation = await session.get(Generation, generation_id)

    assert stored.status == "settled"
    assert stored.refund_credits == 60
    assert balance == 100
    assert len(refunds) == 1
    assert refunds[0].amount == 60
    assert output_generation.status == "completed"
    assert output_generation.output_s3_key.endswith("scene-one.mp4")


@pytest.mark.asyncio
async def test_correction_first_blocks_a_second_production_refund(db_engine, as_system):
    user_id, production_id, generation_id = await _seed_partial_production(db_engine, as_system)
    async with _factory(db_engine)() as session:
        await as_system(session)
        reservation = (await session.execute(select(CreditTransaction).where(
            CreditTransaction.generation_id == generation_id,
            CreditTransaction.type == CreditTransactionType.GENERATION_RESERVATION,
        ))).scalar_one()
        correction, _ = await CreditCorrectionService(session).request(
            source_transaction_id=reservation.id, amount=60,
            reason="Reverse a confirmed duplicate production charge",
            requester_id="admin_a", requester_role="admin",
            idempotency_key=f"shared-budget-correction-{generation_id}",
        )
        correction_id = correction.id
        await session.commit()

    async with _factory(db_engine)() as session:
        await as_system(session)
        await CreditCorrectionService(session).approve(
            correction_id=correction_id, approver_id="admin_b", approver_role="admin",
        )
        await session.commit()

    async with _factory(db_engine)() as session:
        await as_system(session)
        settlement = await open_partial_settlement_case(session, production_id=production_id)
        await session.commit()
        case_id = settlement.id
    async with _factory(db_engine)() as session:
        await as_system(session)
        await request_full_refund(session, case_id=case_id, user_id=user_id)

    async with _factory(db_engine)() as session:
        await as_system(session)
        stored = await session.get(ProductionSettlementCase, case_id)
        balance = (await session.execute(text(
            'SELECT credits FROM auth."user" WHERE id=:uid'
        ), {"uid": user_id})).scalar_one()
        reversals = (await session.execute(select(CreditTransaction).where(
            CreditTransaction.generation_id == generation_id,
            CreditTransaction.type.in_((
                CreditTransactionType.GENERATION_REFUND,
                CreditTransactionType.ADMIN_ADJUSTMENT,
            )),
        ))).scalars().all()
        budget = (await session.execute(select(ProductionBudget).where(
            ProductionBudget.production_id == production_id,
        ))).scalar_one()
        budget_refunds = (await session.execute(select(ProductionBudgetLedger).where(
            ProductionBudgetLedger.production_id == production_id,
            ProductionBudgetLedger.type == "refund",
        ))).scalars().all()
    assert stored.status == "refund_processing"
    assert balance == 100
    assert sum(row.amount for row in reversals) == 60
    assert budget.consumed_credits == 60 and budget.refunded_credits == 0
    assert budget_refunds == []


@pytest.mark.asyncio
async def test_production_refund_first_blocks_a_later_correction(db_engine, as_system):
    user_id, production_id, generation_id = await _seed_partial_production(db_engine, as_system)
    async with _factory(db_engine)() as session:
        await as_system(session)
        settlement = await open_partial_settlement_case(session, production_id=production_id)
        await session.commit()
        case_id = settlement.id
    async with _factory(db_engine)() as session:
        await as_system(session)
        await request_full_refund(session, case_id=case_id, user_id=user_id)

    async with _factory(db_engine)() as session:
        await as_system(session)
        reservation = (await session.execute(select(CreditTransaction).where(
            CreditTransaction.generation_id == generation_id,
            CreditTransaction.type == CreditTransactionType.GENERATION_RESERVATION,
        ))).scalar_one()
        with pytest.raises(InvalidGenerationParamsError):
            await CreditCorrectionService(session).request(
                source_transaction_id=reservation.id, amount=1,
                reason="Reverse a confirmed duplicate production charge",
                requester_id="admin_a", requester_role="admin",
                idempotency_key=f"refund-first-correction-{generation_id}",
            )
        await session.rollback()
    async with _factory(db_engine)() as session:
        await as_system(session)
        budget = (await session.execute(select(ProductionBudget).where(
            ProductionBudget.production_id == production_id,
        ))).scalar_one()
        budget_refunds = (await session.execute(select(ProductionBudgetLedger).where(
            ProductionBudgetLedger.production_id == production_id,
            ProductionBudgetLedger.type == "refund",
        ))).scalars().all()
        stored = (await session.execute(select(ProductionSettlementCase).where(
            ProductionSettlementCase.id == case_id,
        ))).scalar_one()
    assert stored.status == "settled"
    assert budget.consumed_credits == 60 and budget.refunded_credits == 60
    assert len(budget_refunds) == 1 and budget_refunds[0].amount == 60


@pytest.mark.asyncio
async def test_concurrent_correction_and_production_refund_share_one_budget(db_engine, as_system):
    user_id, production_id, generation_id = await _seed_partial_production(db_engine, as_system)
    async with _factory(db_engine)() as session:
        await as_system(session)
        settlement = await open_partial_settlement_case(session, production_id=production_id)
        await session.commit()
        case_id = settlement.id

    async def request_correction():
        async with _factory(db_engine)() as session:
            await as_system(session)
            reservation = (await session.execute(select(CreditTransaction).where(
                CreditTransaction.generation_id == generation_id,
                CreditTransaction.type == CreditTransactionType.GENERATION_RESERVATION,
            ))).scalar_one()
            case, created = await CreditCorrectionService(session).request(
                source_transaction_id=reservation.id, amount=60,
                reason="Reverse a confirmed duplicate production charge",
                requester_id="admin_a", requester_role="admin",
                idempotency_key=f"shared-budget-concurrent-{generation_id}",
            )
            await session.commit()
            return case.id if created else None

    async def settle_refund():
        async with _factory(db_engine)() as session:
            await as_system(session)
            return await request_full_refund(session, case_id=case_id, user_id=user_id)

    correction_id, settlement_result = await asyncio.gather(
        request_correction(), settle_refund(), return_exceptions=True,
    )
    if isinstance(correction_id, Exception):
        assert isinstance(correction_id, InvalidGenerationParamsError)
        assert settlement_result.status == "settled"
    else:
        async with _factory(db_engine)() as session:
            await as_system(session)
            await CreditCorrectionService(session).approve(
                correction_id=correction_id, approver_id="admin_b", approver_role="admin",
            )
            await session.commit()
        async with _factory(db_engine)() as session:
            await as_system(session)
            await request_full_refund(session, case_id=case_id, user_id=user_id)
            settlement_result = await session.get(ProductionSettlementCase, case_id)
        assert settlement_result.status == "refund_processing"

    async with _factory(db_engine)() as session:
        await as_system(session)
        balance = (await session.execute(text(
            'SELECT credits FROM auth."user" WHERE id=:uid'
        ), {"uid": user_id})).scalar_one()
        reversal_rows = (await session.execute(select(CreditTransaction).where(
            CreditTransaction.generation_id == generation_id,
            CreditTransaction.type.in_((
                CreditTransactionType.GENERATION_REFUND,
                CreditTransactionType.ADMIN_ADJUSTMENT,
            )),
        ))).scalars().all()
        budget = (await session.execute(select(ProductionBudget).where(
            ProductionBudget.production_id == production_id,
        ))).scalar_one()
        budget_refunds = (await session.execute(select(ProductionBudgetLedger).where(
            ProductionBudgetLedger.production_id == production_id,
            ProductionBudgetLedger.type == "refund",
        ))).scalars().all()
    assert balance == 100
    assert sum(row.amount for row in reversal_rows) == 60
    assert budget.consumed_credits == 60
    if settlement_result.status == "settled":
        assert budget.refunded_credits == 60
        assert len(budget_refunds) == 1 and budget_refunds[0].amount == 60
    else:
        assert budget.refunded_credits == 0
        assert budget_refunds == []


@pytest.mark.asyncio
async def test_expired_refund_only_offer_settles_once_and_preserves_usable_output(db_engine, as_system):
    user_id, production_id, generation_id = await _seed_partial_production(db_engine, as_system)
    async with _factory(db_engine)() as session:
        await as_system(session)
        case = await open_partial_settlement_case(session, production_id=production_id)
        case.response_deadline = datetime.now(UTC) - timedelta(seconds=1)
        await session.commit()
        case_id = case.id

    assert await process_due_production_settlements() >= 1

    async with _factory(db_engine)() as session:
        await as_system(session)
        stored = await session.get(ProductionSettlementCase, case_id)
        balance = (await session.execute(
            text('SELECT credits FROM auth."user" WHERE id=:uid'), {"uid": user_id},
        )).scalar_one()
        refunds = (await session.execute(
            select(CreditTransaction).where(
                CreditTransaction.generation_id == generation_id,
                CreditTransaction.type == CreditTransactionType.GENERATION_REFUND,
            )
        )).scalars().all()
        output_generation = await session.get(Generation, generation_id)

    assert stored.status == "settled"
    assert stored.user_decision == "automatic_full_refund_after_expiry"
    assert balance == 100
    assert len(refunds) == 1
    assert output_generation.status == "completed"


@pytest.mark.asyncio
async def test_refund_processing_without_retry_timestamp_recovers_after_restart(db_engine, as_system):
    user_id, production_id, generation_id = await _seed_partial_production(db_engine, as_system)
    async with _factory(db_engine)() as session:
        await as_system(session)
        case = await open_partial_settlement_case(session, production_id=production_id)
        case.status = "refund_processing"
        case.user_decision = "full_refund"
        case.user_decision_at = datetime.now(UTC)
        case.refund_started_at = datetime.now(UTC)
        case.refund_attempts = 1
        case.next_refund_retry_at = None  # legacy crash window
        await session.commit()
        case_id = case.id

    assert await process_due_production_settlements() >= 1

    async with _factory(db_engine)() as session:
        await as_system(session)
        stored = await session.get(ProductionSettlementCase, case_id)
        balance = (await session.execute(text(
            'SELECT credits FROM auth."user" WHERE id=:uid'
        ), {"uid": user_id})).scalar_one()
        refunds = (await session.execute(select(CreditTransaction).where(
            CreditTransaction.generation_id == generation_id,
            CreditTransaction.type == CreditTransactionType.GENERATION_REFUND,
        ))).scalars().all()
    assert stored.status == "settled"
    assert balance == 100
    assert len(refunds) == 1


@pytest.mark.asyncio
async def test_completed_reminders_do_not_starve_due_refund_batch(db_engine, as_system):
    user_id, production_id, _generation_id = await _seed_partial_production(db_engine, as_system)
    now = datetime.now(UTC)
    async with _factory(db_engine)() as session:
        await as_system(session)
        target = await open_partial_settlement_case(session, production_id=production_id)
        target.status = "refund_processing"
        target.user_decision = "full_refund"
        target.user_decision_at = now
        target.refund_started_at = now
        target.refund_attempts = 1
        target.next_refund_retry_at = None

        project_id = (await session.execute(
            select(Production.project_id).where(Production.id == production_id)
        )).scalar_one()
        stale_cases = []
        for index in range(2):
            stale_production_id = new_id("oldprod")
            stale_case_id = new_id("oldcase")
            stale_prompt_at = now - timedelta(days=6)
            stale_cases.append(stale_case_id)
            session.add(Production(
                id=stale_production_id,
                project_id=project_id,
                user_id=user_id,
                status="failed",
                execution_status="failed",
            ))
            session.add(ProductionSettlementCase(
                id=stale_case_id,
                production_id=stale_production_id,
                project_id=project_id,
                user_id=user_id,
                status="awaiting_user_choice",
                reason="Previously reminded synthetic case",
                original_quote_credits=100,
                charged_credits=0,
                refund_credits=0,
                charge_snapshot_json=[],
                usable_outputs_json=[],
                failed_scenes_json=[],
                quote_snapshot_json={},
                prompt_saved_at=stale_prompt_at,
                response_deadline=now + timedelta(days=1),
            ))
            for reminder_day in (3, 6):
                session.add(ProductionSettlementEvent(
                    id=new_id("sevent"),
                    case_id=stale_case_id,
                    user_id=user_id,
                    actor_id="system",
                    actor_role="system",
                    action=f"user_reminder_day_{reminder_day}",
                    details_json={},
                ))
        await session.commit()
        target_id = target.id

    await process_due_production_settlements(limit=2)

    async with _factory(db_engine)() as session:
        await as_system(session)
        stored_target = await session.get(ProductionSettlementCase, target_id)
        stored_stale = (await session.execute(
            select(ProductionSettlementCase).where(
                ProductionSettlementCase.id.in_(stale_cases)
            )
        )).scalars().all()

    assert stored_target.status == "settled"
    assert len(stored_stale) == 2
    assert all(case.status == "awaiting_user_choice" for case in stored_stale)


@pytest.mark.asyncio
async def test_day_three_and_day_six_reminders_are_durable_and_deduplicated(db_engine, as_system, monkeypatch):
    @asynccontextmanager
    async def test_system_session():
        async with async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)() as session:
            await as_system(session)
            yield session

    monkeypatch.setattr("app.jobs.cleanup.system_session", test_system_session)
    _, production_id, _ = await _seed_partial_production(db_engine, as_system)
    async with _factory(db_engine)() as session:
        await as_system(session)
        case = await open_partial_settlement_case(session, production_id=production_id)
        case.prompt_saved_at = datetime.now(UTC) - timedelta(days=6)
        case.response_deadline = case.prompt_saved_at + timedelta(days=7)
        await session.commit()
        case_id = case.id

    await process_due_production_settlements()
    await process_due_production_settlements()

    async with _factory(db_engine)() as session:
        await as_system(session)
        stored = await session.get(ProductionSettlementCase, case_id)
        reminders = (await session.execute(
            select(ProductionSettlementCase.id).where(
                ProductionSettlementCase.id == case_id,
                ProductionSettlementCase.status == "awaiting_user_choice",
            )
        )).all()
        actions = (await session.execute(text(
            "SELECT action FROM core.production_settlement_event "
            "WHERE case_id=:case_id AND action LIKE 'user_reminder_day_%' ORDER BY action"
        ), {"case_id": case_id})).scalars().all()

    assert stored.status == "awaiting_user_choice"
    assert reminders
    assert actions == ["user_reminder_day_3", "user_reminder_day_6"]
