"""Database-level proof of credit-refund idempotency (T11B).

These tests need the disposable PostgreSQL database; they are skipped unless
`TEST_DATABASE_URL` is set (see `conftest.py`). They are the evidence for the
concurrency and rollback claims that the in-memory fakes in
`tests/test_credit_refund_idempotency.py` deliberately cannot make.

Run against the disposable database:

    docker compose -f docker-compose.test.yml -p vividgen-test up -d
    ... alembic upgrade head ...
    TEST_DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:55432/vividgen_test \\
      pytest tests/integration_recovered/test_credit_refund_idempotency_recovered.py -m integration

The same run also proves that migration 0012's partial unique index is present
and that `ON CONFLICT` inference against it works (if it did not, every refund
insert would raise instead of deduplicating).
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.constants import CreditTransactionType
from app.models.credit import CreditTransaction
from app.repository.credits import CreditRepository
from app.services.credits.service import CreditService
from app.services.generation.service import GenerationService

from .conftest import new_id

pytestmark = pytest.mark.integration


def _factory(engine):
    return async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


async def _balance(engine, as_system, user_id: str) -> int:
    async with _factory(engine)() as session:
        await as_system(session)
        return await CreditService(session).balance(user_id)


async def _refund_rows(engine, as_system, generation_id: str) -> list[tuple[int, str | None]]:
    async with _factory(engine)() as session:
        await as_system(session)
        rows = (await session.execute(
            text(
                "SELECT amount, external_reference FROM core.credit_transaction "
                "WHERE generation_id = :gid AND type = :type ORDER BY created_at"
            ),
            {"gid": generation_id, "type": CreditTransactionType.GENERATION_REFUND},
        )).all()
        return [(int(amount), reference) for amount, reference in rows]


async def _generation_status(engine, as_system, generation_id: str) -> str:
    async with _factory(engine)() as session:
        await as_system(session)
        return str((await session.execute(
            text("SELECT status FROM core.generation WHERE id = :gid"), {"gid": generation_id},
        )).scalar_one())


async def _new_user(engine, as_system, *, credits: int = 100) -> str:
    user_id = new_id("user")
    async with _factory(engine)() as session:
        await as_system(session)
        await session.execute(
            text('INSERT INTO auth."user" (id, name, email, "updatedAt", credits) VALUES (:id, :name, :email, now(), :credits)'),
            {"id": user_id, "name": user_id, "email": f"{user_id}@test.local", "credits": credits},
        )
        await session.commit()
    return user_id


async def _new_generation(
    engine, as_system, user_id: str, *, reserved: int, balance_before: int, status: str = "processing",
) -> SimpleNamespace:
    """One generation plus the reservation ledger row `create()` would write."""
    generation_id, reservation_id, model_id = new_id("gen"), new_id("reservation"), new_id("model")
    async with _factory(engine)() as session:
        await as_system(session)
        await session.execute(text(
            "INSERT INTO core.ai_model (id, provider, provider_model_id, name, generation_type, pricing_unit, provider_price_usd) "
            "VALUES (:id, 'fake', :id, 'Refund fixture', 'text_to_image', 'image', 0.01) ON CONFLICT (id) DO NOTHING"
        ), {"id": model_id})
        await session.execute(text(
            "INSERT INTO core.generation (id, user_id, type, status, model_id, estimated_provider_cost_usd, credits_reserved) "
            "VALUES (:gid, :uid, 'text_to_image', :status, :model, 0.01, :reserved)"
        ), {
            "gid": generation_id, "uid": user_id, "status": status,
            "model": model_id, "reserved": reserved,
        })
        await session.execute(text(
            "INSERT INTO core.credit_transaction "
            "(id, user_id, generation_id, type, amount, balance_before, balance_after, description) "
            "VALUES (:rid, :uid, :gid, :type, :amount, :before, :after, 'Reserved for refund fixture')"
        ), {
            "rid": reservation_id, "uid": user_id, "gid": generation_id,
            "type": CreditTransactionType.GENERATION_RESERVATION, "amount": -reserved,
            "before": balance_before, "after": balance_before - reserved,
        })
        # Mirror `credits.reserve`: the ledger row and the debit move together.
        await session.execute(text(
            'UPDATE auth."user" SET credits = :after WHERE id = :uid'
        ), {"after": balance_before - reserved, "uid": user_id})
        await session.commit()
    return SimpleNamespace(
        user_id=user_id, generation_id=generation_id,
        reservation_id=reservation_id, reserved=reserved,
    )


async def _seed(engine, as_system, *, credits: int = 100, reserved: int = 40) -> SimpleNamespace:
    user_id = await _new_user(engine, as_system, credits=credits)
    return await _new_generation(
        engine, as_system, user_id, reserved=reserved, balance_before=credits,
    )


async def test_repeated_refunds_from_separate_sessions_credit_once(db_engine, as_system):
    """Criteria 1 and 4: the retry returns the settled balance, no new entry."""
    fixture = await _seed(db_engine, as_system)

    for _ in range(2):
        async with _factory(db_engine)() as session:
            await as_system(session)
            returned = await CreditService(session).refund(
                fixture.user_id, fixture.generation_id, fixture.reserved,
                "Refund: PROVIDER_SUBMIT_FAILED",
            )
            await session.commit()
        assert returned == 100

    assert await _balance(db_engine, as_system, fixture.user_id) == 100
    assert await _refund_rows(db_engine, as_system, fixture.generation_id) == [
        (fixture.reserved, f"refund:{fixture.reservation_id}"),
    ]


async def test_concurrent_refunds_from_two_sessions_credit_once(db_engine, as_system):
    """Criterion 3: two sessions racing cannot credit the balance twice."""

    async def attempt(fixture):
        async with _factory(db_engine)() as session:
            await as_system(session)
            await CreditService(session).refund(
                fixture.user_id, fixture.generation_id, fixture.reserved,
                "Refund: PROVIDER_SUBMIT_FAILED",
            )
            await session.commit()

    fixture = await _seed(db_engine, as_system)
    await asyncio.gather(attempt(fixture), attempt(fixture))

    assert await _balance(db_engine, as_system, fixture.user_id) == 100
    assert len(await _refund_rows(db_engine, as_system, fixture.generation_id)) == 1


async def test_rollback_leaves_no_balance_change_and_no_refund_row(db_engine, as_system):
    """Criterion 5: the refund and the balance move or revert together."""
    fixture = await _seed(db_engine, as_system)

    async with _factory(db_engine)() as session:
        await as_system(session)
        returned = await CreditService(session).refund(
            fixture.user_id, fixture.generation_id, fixture.reserved, "Refund: rolled back",
        )
        assert returned == 100  # visible inside the uncommitted transaction
        await session.rollback()

    assert await _balance(db_engine, as_system, fixture.user_id) == 60
    assert await _refund_rows(db_engine, as_system, fixture.generation_id) == []


async def test_duplicate_provider_error_callback_refunds_once(db_engine, as_system):
    """Criterion 6: the separate sessions/commits webhook retry path."""
    fixture = await _seed(db_engine, as_system)

    for _ in range(2):
        async with _factory(db_engine)() as session:
            await as_system(session)
            service = GenerationService(session)
            row = await service.generations.get_for_update(fixture.generation_id)
            await service.handle_provider_error(
                row, error_message="invalid prompt", status_code=400,
            )
            await session.commit()

    assert await _generation_status(db_engine, as_system, fixture.generation_id) == "refunded"
    assert await _balance(db_engine, as_system, fixture.user_id) == 100
    assert await _refund_rows(db_engine, as_system, fixture.generation_id) == [
        (fixture.reserved, f"refund:{fixture.reservation_id}"),
    ]


async def test_ledger_insert_yields_to_an_existing_reference(db_engine, as_system):
    """Criterion 2 at the ledger: ON CONFLICT infers 0012's partial unique index."""
    fixture = await _seed(db_engine, as_system)
    async with _factory(db_engine)() as session:
        await as_system(session)
        await CreditService(session).refund(
            fixture.user_id, fixture.generation_id, fixture.reserved, "Refund: first",
        )
        await session.commit()

    async with _factory(db_engine)() as session:
        await as_system(session)
        duplicate = CreditTransaction(
            id=new_id("duplicate"), user_id=fixture.user_id, generation_id=fixture.generation_id,
            type=CreditTransactionType.GENERATION_REFUND, amount=fixture.reserved,
            balance_before=100, balance_after=100 + fixture.reserved, description="Refund: duplicate",
            external_reference=f"refund:{fixture.reservation_id}",
        )
        inserted = await CreditRepository(session).record_transaction_once(duplicate)
        await session.commit()

    assert inserted is False
    assert await _balance(db_engine, as_system, fixture.user_id) == 100
    assert len(await _refund_rows(db_engine, as_system, fixture.generation_id)) == 1


async def test_refund_larger_than_reservation_is_rejected(db_engine, as_system):
    """Criterion 8: the ledger refuses to refund more than the reservation took."""
    fixture = await _seed(db_engine, as_system)

    async with _factory(db_engine)() as session:
        await as_system(session)
        with pytest.raises(ValueError, match="exceeds"):
            await CreditService(session).refund(
                fixture.user_id, fixture.generation_id, fixture.reserved + 1, "Refund: too much",
            )
        await session.rollback()

    assert await _balance(db_engine, as_system, fixture.user_id) == 60
    assert await _refund_rows(db_engine, as_system, fixture.generation_id) == []


async def test_partial_reconciliation_refund_is_single_and_bounded(db_engine, as_system):
    """The completion-time partial refund keeps its semantics and is idempotent."""
    fixture = await _seed(db_engine, as_system)

    for _ in range(2):
        async with _factory(db_engine)() as session:
            await as_system(session)
            await CreditService(session).refund(
                fixture.user_id, fixture.generation_id, 15, "Billing reconciliation",
            )
            await session.commit()

    assert await _balance(db_engine, as_system, fixture.user_id) == 75
    assert await _refund_rows(db_engine, as_system, fixture.generation_id) == [
        (15, f"refund:{fixture.reservation_id}"),
    ]


async def test_different_reservations_refund_independently(db_engine, as_system):
    """Criterion 7: the key is per reservation, so a second generation still refunds."""
    user_id = await _new_user(db_engine, as_system, credits=87)
    first = await _new_generation(
        db_engine, as_system, user_id, reserved=8, balance_before=87,
    )
    second = await _new_generation(
        db_engine, as_system, user_id, reserved=5, balance_before=79,
    )

    async with _factory(db_engine)() as session:
        await as_system(session)
        await CreditService(session).refund(user_id, first.generation_id, 8, "Refund: A")
        await session.commit()

    async with _factory(db_engine)() as session:
        await as_system(session)
        await CreditService(session).refund(user_id, second.generation_id, 5, "Refund: B")
        await session.commit()

    assert await _balance(db_engine, as_system, user_id) == 87
    assert await _refund_rows(db_engine, as_system, first.generation_id) == [
        (8, f"refund:{first.reservation_id}"),
    ]
    assert await _refund_rows(db_engine, as_system, second.generation_id) == [
        (5, f"refund:{second.reservation_id}"),
    ]


async def test_external_reference_unique_index_is_present_and_partial(db_engine, as_system):
    """The guarantee depends on this index; fail loudly if a DB is missing it."""
    async with _factory(db_engine)() as session:
        await as_system(session)
        definition = (await session.execute(text(
            "SELECT indexdef FROM pg_indexes "
            "WHERE schemaname = 'core' AND indexname = 'uq_credit_transaction_external_reference'"
        ))).scalar_one_or_none()

    assert definition is not None
    assert "UNIQUE" in definition
    assert "external_reference IS NOT NULL" in definition
