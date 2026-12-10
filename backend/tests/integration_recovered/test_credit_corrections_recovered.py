"""Database-level proof of two-admin settled-credit correction safety."""

from __future__ import annotations

import asyncio

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.constants import CreditTransactionType
from app.core.exceptions import (
    IdempotencyConflictError,
    InsufficientCreditsError,
    InvalidGenerationParamsError,
)
from app.models.credit import CreditTransaction
from app.services.credits.corrections import CreditCorrectionService
from app.services.credits.service import CreditService

from .conftest import new_id

pytestmark = pytest.mark.integration


def _factory(engine):
    return async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


async def _seed_settled_charge(engine, as_system, *, credits: int = 50):
    user_id = new_id("user")
    transaction_id = new_id("charge")
    generation_id = new_id("generation")
    model_id = new_id("model")
    async with _factory(engine)() as session:
        await as_system(session)
        await session.execute(
            text('INSERT INTO auth."user" (id, name, email, "updatedAt", credits) VALUES (:id, :name, :email, now(), :credits)'),
            {"id": user_id, "name": user_id, "email": f"{user_id}@test.local", "credits": credits},
        )
        await session.execute(text(
            "INSERT INTO core.ai_model "
            "(id, provider, provider_model_id, name, generation_type, pricing_unit, provider_price_usd) "
            "VALUES (:id, 'fake', :provider_id, 'Correction fixture', 'text_to_video', 'second', 0.01)"
        ), {"id": model_id, "provider_id": f"provider-{model_id}"})
        await session.execute(text(
            "INSERT INTO core.generation "
            "(id, user_id, type, status, model_id, estimated_provider_cost_usd, credits_reserved, credits_charged) "
            "VALUES (:id, :user_id, 'text_to_video', 'completed', :model_id, 0.01, 100, 72)"
        ), {"id": generation_id, "user_id": user_id, "model_id": model_id})
        session.add(CreditTransaction(
            id=transaction_id,
            user_id=user_id,
            generation_id=generation_id,
            type=CreditTransactionType.GENERATION_RESERVATION,
            amount=-100,
            balance_before=credits + 72,
            balance_after=credits - 28,
            description="Reservation for completed test generation",
        ))
        session.add(CreditTransaction(
            id=new_id("refund"),
            user_id=user_id,
            generation_id=generation_id,
            type=CreditTransactionType.GENERATION_REFUND,
            amount=28,
            balance_before=credits - 28,
            balance_after=credits,
            description="Release unused generation reservation",
        ))
        await session.commit()
    return user_id, transaction_id


async def _request(engine, as_system, *, requester: str, user_id: str, source_id: str, key: str):
    async with _factory(engine)() as session:
        await as_system(session)
        case, created = await CreditCorrectionService(session).request(
            source_transaction_id=source_id,
            amount=50,
            reason="Reverse a confirmed duplicate charge",
            requester_id=requester,
            requester_role="admin",
            idempotency_key=key,
        )
        assert case.user_id == user_id
        await session.commit()
        return case.id, created


async def _balance(engine, as_system, user_id: str) -> int:
    async with _factory(engine)() as session:
        await as_system(session)
        return await CreditService(session).balance(user_id)


async def _seed_settled_refund(engine, as_system, *, credits: int = 20):
    user_id = new_id("user")
    transaction_id = new_id("refund")
    async with _factory(engine)() as session:
        await as_system(session)
        await session.execute(
            text('INSERT INTO auth."user" (id, name, email, "updatedAt", credits) VALUES (:id, :name, :email, now(), :credits)'),
            {"id": user_id, "name": user_id, "email": f"{user_id}@test.local", "credits": credits},
        )
        session.add(CreditTransaction(
            id=transaction_id,
            user_id=user_id,
            generation_id=None,
            type=CreditTransactionType.GENERATION_REFUND,
            amount=100,
            balance_before=0,
            balance_after=100,
            description="Settled test refund; later credits were spent",
        ))
        await session.commit()
    return user_id, transaction_id


async def test_requester_cannot_approve_and_distinct_admin_applies_once(db_engine, as_system):
    user_id, source_id = await _seed_settled_charge(db_engine, as_system)
    correction_id, created = await _request(
        db_engine, as_system, requester="admin_a", user_id=user_id, source_id=source_id, key=f"{source_id}:corr-request-1",
    )
    assert created is True

    async with _factory(db_engine)() as session:
        await as_system(session)
        with pytest.raises(InvalidGenerationParamsError):
            await CreditCorrectionService(session).approve(
                correction_id=correction_id, approver_id="admin_a", approver_role="admin",
            )

    async with _factory(db_engine)() as session:
        await as_system(session)
        case = await CreditCorrectionService(session).approve(
            correction_id=correction_id, approver_id="admin_b", approver_role="admin",
        )
        await session.commit()
        assert case.status == "applied"
        applied_txn_id = case.applied_transaction_id

    assert await _balance(db_engine, as_system, user_id) == 100
    async with _factory(db_engine)() as session:
        await as_system(session)
        rows = (await session.execute(text(
            "SELECT id, amount FROM core.credit_transaction WHERE external_reference = :reference"
        ), {"reference": f"credit-correction:{correction_id}"})).all()
    assert rows == [(applied_txn_id, 50)]


async def test_same_idempotency_key_returns_same_request_and_changed_body_conflicts(db_engine, as_system):
    user_id, source_id = await _seed_settled_charge(db_engine, as_system)
    first_id, created = await _request(
        db_engine, as_system, requester="admin_a", user_id=user_id, source_id=source_id, key=f"{source_id}:same-key",
    )
    replay_id, replay_created = await _request(
        db_engine, as_system, requester="admin_a", user_id=user_id, source_id=source_id, key=f"{source_id}:same-key",
    )
    assert created is True
    assert replay_created is False
    assert replay_id == first_id

    async with _factory(db_engine)() as session:
        await as_system(session)
        with pytest.raises(IdempotencyConflictError):
            await CreditCorrectionService(session).request(
                source_transaction_id=source_id,
                amount=25,
                reason="Changed correction amount",
                requester_id="admin_a",
                requester_role="admin",
                idempotency_key=f"{source_id}:same-key",
            )


async def test_concurrent_approval_cannot_apply_twice(db_engine, as_system):
    user_id, source_id = await _seed_settled_charge(db_engine, as_system)
    correction_id, _ = await _request(
        db_engine, as_system, requester="admin_a", user_id=user_id, source_id=source_id, key=f"{source_id}:concurrent-key",
    )

    async def approve(admin_id: str):
        async with _factory(db_engine)() as session:
            await as_system(session)
            case = await CreditCorrectionService(session).approve(
                correction_id=correction_id, approver_id=admin_id, approver_role="admin",
            )
            await session.commit()
            return case.status

    results = await asyncio.gather(
        approve("admin_b"),
        approve("admin_c"),
        return_exceptions=True,
    )
    assert sum(result == "applied" for result in results) == 1
    assert sum(isinstance(result, InvalidGenerationParamsError) for result in results) == 1
    assert await _balance(db_engine, as_system, user_id) == 100


async def test_rejected_correction_is_audited_and_never_changes_balance(db_engine, as_system):
    user_id, source_id = await _seed_settled_charge(db_engine, as_system)
    correction_id, _ = await _request(
        db_engine, as_system, requester="admin_a", user_id=user_id, source_id=source_id, key=f"{source_id}:reject-key",
    )
    async with _factory(db_engine)() as session:
        await as_system(session)
        case = await CreditCorrectionService(session).reject(
            correction_id=correction_id,
            approver_id="admin_b",
            approver_role="admin",
            reason="Evidence does not support this requested correction",
        )
        await session.commit()
        assert case.status == "rejected"
        assert case.approved_by == "admin_b"
    assert await _balance(db_engine, as_system, user_id) == 50
    async with _factory(db_engine)() as session:
        await as_system(session)
        event_actions = (await session.execute(text(
            "SELECT action FROM core.credit_correction_event WHERE correction_id = :id ORDER BY created_at"
        ), {"id": correction_id})).scalars().all()
    assert event_actions == ["correction_requested", "correction_rejected"]


async def test_correction_that_would_create_negative_balance_rolls_back(db_engine, as_system):
    user_id, source_id = await _seed_settled_refund(db_engine, as_system)
    async with _factory(db_engine)() as session:
        await as_system(session)
        case, _ = await CreditCorrectionService(session).request(
            source_transaction_id=source_id,
            amount=-50,
            reason="Reverse a refund that was incorrectly issued",
            requester_id="admin_a",
            requester_role="admin",
            idempotency_key=f"{source_id}:negative-balance-key",
        )
        correction_id = case.id
        await session.commit()

    async with _factory(db_engine)() as session:
        await as_system(session)
        with pytest.raises(InsufficientCreditsError):
            await CreditCorrectionService(session).approve(
                correction_id=correction_id,
                approver_id="admin_b",
                approver_role="admin",
            )
        await session.rollback()

    assert await _balance(db_engine, as_system, user_id) == 20
    async with _factory(db_engine)() as session:
        await as_system(session)
        status = (await session.execute(text(
            "SELECT status FROM core.credit_correction_case WHERE id = :id"
        ), {"id": correction_id})).scalar_one()
        correction_entries = (await session.execute(text(
            "SELECT count(*) FROM core.credit_transaction WHERE external_reference = :reference"
        ), {"reference": f"credit-correction:{correction_id}"})).scalar_one()
    assert status == "pending"
    assert correction_entries == 0
