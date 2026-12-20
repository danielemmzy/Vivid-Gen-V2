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
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.constants import CreditTransactionType
from app.models.credit import CreditTransaction
from app.models.generation import Generation
from app.models.generation_attempt import GenerationAttempt
from app.models.production import Production
from app.models.production_budget import ProductionBudget, ProductionBudgetLedger
from app.models.project import Project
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
        rows = (
            await session.execute(
                text(
                    "SELECT amount, external_reference FROM core.credit_transaction "
                    "WHERE generation_id = :gid AND type = :type ORDER BY created_at"
                ),
                {"gid": generation_id, "type": CreditTransactionType.GENERATION_REFUND},
            )
        ).all()
        return [(int(amount), reference) for amount, reference in rows]


async def _generation_status(engine, as_system, generation_id: str) -> str:
    async with _factory(engine)() as session:
        await as_system(session)
        return str(
            (
                await session.execute(
                    text("SELECT status FROM core.generation WHERE id = :gid"),
                    {"gid": generation_id},
                )
            ).scalar_one()
        )


async def _new_user(engine, as_system, *, credits: int = 100) -> str:
    user_id = new_id("user")
    async with _factory(engine)() as session:
        await as_system(session)
        await session.execute(
            text(
                'INSERT INTO auth."user" (id, name, email, "updatedAt", credits) VALUES (:id, :name, :email, now(), :credits)'
            ),
            {"id": user_id, "name": user_id, "email": f"{user_id}@test.local", "credits": credits},
        )
        await session.commit()
    return user_id


async def _new_generation(
    engine,
    as_system,
    user_id: str,
    *,
    reserved: int,
    balance_before: int,
    status: str = "processing",
) -> SimpleNamespace:
    """One generation plus the reservation ledger row `create()` would write."""
    generation_id, reservation_id, model_id = new_id("gen"), new_id("reservation"), new_id("model")
    async with _factory(engine)() as session:
        await as_system(session)
        await session.execute(
            text(
                "INSERT INTO core.ai_model (id, provider, provider_model_id, name, generation_type, pricing_unit, provider_price_usd) "
                "VALUES (:id, 'fake', :id, 'Refund fixture', 'text_to_image', 'image', 0.01) ON CONFLICT (id) DO NOTHING"
            ),
            {"id": model_id},
        )
        await session.execute(
            text(
                "INSERT INTO core.generation (id, user_id, type, status, model_id, estimated_provider_cost_usd, credits_reserved) "
                "VALUES (:gid, :uid, 'text_to_image', :status, :model, 0.01, :reserved)"
            ),
            {
                "gid": generation_id,
                "uid": user_id,
                "status": status,
                "model": model_id,
                "reserved": reserved,
            },
        )
        await session.execute(
            text(
                "INSERT INTO core.credit_transaction "
                "(id, user_id, generation_id, type, amount, balance_before, balance_after, description) "
                "VALUES (:rid, :uid, :gid, :type, :amount, :before, :after, 'Reserved for refund fixture')"
            ),
            {
                "rid": reservation_id,
                "uid": user_id,
                "gid": generation_id,
                "type": CreditTransactionType.GENERATION_RESERVATION,
                "amount": -reserved,
                "before": balance_before,
                "after": balance_before - reserved,
            },
        )
        # Mirror `credits.reserve`: the ledger row and the debit move together.
        await session.execute(
            text('UPDATE auth."user" SET credits = :after WHERE id = :uid'),
            {"after": balance_before - reserved, "uid": user_id},
        )
        await session.commit()
    return SimpleNamespace(
        user_id=user_id,
        generation_id=generation_id,
        reservation_id=reservation_id,
        reserved=reserved,
    )


async def _seed(engine, as_system, *, credits: int = 100, reserved: int = 40) -> SimpleNamespace:
    user_id = await _new_user(engine, as_system, credits=credits)
    return await _new_generation(
        engine,
        as_system,
        user_id,
        reserved=reserved,
        balance_before=credits,
    )


async def test_repeated_refunds_from_separate_sessions_credit_once(db_engine, as_system):
    """Criteria 1 and 4: the retry returns the settled balance, no new entry."""
    fixture = await _seed(db_engine, as_system)

    for _ in range(2):
        async with _factory(db_engine)() as session:
            await as_system(session)
            returned = await CreditService(session).refund(
                fixture.user_id,
                fixture.generation_id,
                fixture.reserved,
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
                fixture.user_id,
                fixture.generation_id,
                fixture.reserved,
                "Refund: PROVIDER_SUBMIT_FAILED",
            )
            await session.commit()

    fixture = await _seed(db_engine, as_system)
    await asyncio.gather(attempt(fixture), attempt(fixture))

    assert await _balance(db_engine, as_system, fixture.user_id) == 100


@pytest.mark.parametrize("mirror_state", ["valid", "missing", "conflicting"])
async def test_reconciliation_refund_revalidates_attempt_and_updates_both_ledgers(
    db_engine, as_system, monkeypatch, mirror_state
):
    """Real scheduler authority and both ledgers; only provider I/O is contained."""
    from app.core.config import settings

    from app.scheduler import tasks
    from app.services.generation.service import GenerationService

    user_id = await _new_user(db_engine, as_system)
    generation_id = new_id("gen")
    project_id = new_id("proj")
    production_id = new_id("prod")
    model_id = "seedream-v4"
    provider_request_id = f"fal_{new_id('attempt')}"
    legitimate_id, legitimate_production, legitimate_project = new_id("gen"), new_id("prod"), new_id("proj")
    legitimate_request = f"fal_{new_id('attempt')}"

    async with _factory(db_engine)() as session:
        await as_system(session)
        project = Project(
            id=project_id,
            user_id=user_id,
            title="Reconciliation settlement",
            status="generating",
            aspect_ratio="16:9",
            resolution="720p",
        )
        session.add(project)
        await session.flush()
        production = Production(
            id=production_id,
            project_id=project_id,
            user_id=user_id,
            status="running",
            execution_status="running",
            production_type="movie",
        )
        session.add(production)
        await session.flush()
        project.current_production_id = production_id
        session.add(
            ProductionBudget(
                id=new_id("pbud"),
                production_id=production_id,
                project_id=project_id,
                user_id=user_id,
                estimated_credits=4,
                reserved_credits=4,
                consumed_credits=0,
                refunded_credits=0,
                status="executing",
            )
        )
        session.add(
            Generation(
                id=generation_id,
                user_id=user_id,
                type="text_to_image",
                status="processing",
                model_id=model_id,
                provider_request_id=provider_request_id,
                production_id=production_id,
                estimated_provider_cost_usd=0.01,
                credits_reserved=4,
                credits_charged=0,
                created_at=datetime(2000, 1, 1, tzinfo=UTC),
                metadata_json={
                    "model_snapshot": {"provider": "fal"},
                    "dispatch_intent": {
                        "status": "admitted",
                        "provider_request_id": provider_request_id,
                    },
                },
            )
        )
        await session.flush()
        session.add_all(
            [
                CreditTransaction(
                    id=new_id("reserve"),
                    user_id=user_id,
                    generation_id=generation_id,
                    type=CreditTransactionType.GENERATION_RESERVATION,
                    amount=-4,
                    balance_before=100,
                    balance_after=96,
                    description="reconciliation fixture",
                ),
                GenerationAttempt(
                    id=new_id("attempt"),
                    generation_id=generation_id,
                    production_id=production_id,
                    user_id=user_id,
                    attempt_number=1,
                    provider="fal",
                    model_id=model_id,
                    status="succeeded",
                    response_metadata={"provider_request_id": provider_request_id},
                ),
                ProductionBudgetLedger(
                    id=new_id("pbl"),
                    production_id=production_id,
                    budget_id=(
                        await session.execute(
                            select(ProductionBudget.id).where(
                                ProductionBudget.production_id == production_id
                            )
                        )
                    ).scalar_one(),
                    user_id=user_id,
                    type="reserve",
                    amount=4,
                ),
            ]
        )
        await session.execute(
            text('UPDATE auth."user" SET credits = 96 WHERE id = :uid'),
            {"uid": user_id},
        )
        await session.commit()

    async with _factory(db_engine)() as session:
        await as_system(session)
        budget = (await session.execute(select(ProductionBudget).where(
            ProductionBudget.production_id == production_id,
        ))).scalar_one()
        if mirror_state == "missing":
            await session.execute(delete(ProductionBudgetLedger).where(
                ProductionBudgetLedger.production_id == production_id,
            ))
            await session.delete(budget)
        elif mirror_state == "conflicting":
            budget.refunded_credits = 3
            session.add(ProductionBudgetLedger(
                id=new_id("pbl"), production_id=production_id, budget_id=budget.id,
                user_id=user_id, type="refund", amount=3,
                reference_type="generation", reference_id=generation_id,
            ))
        await session.commit()

    def contained_status(_model, request_id, *, with_logs=False):
        if request_id not in {provider_request_id, legitimate_request}:
            raise RuntimeError("no contained evidence for another fixture")
        return {"status": "ERROR", "request_id": request_id}

    def forbidden_provider_result(*_args, **_kwargs):
        pytest.fail("a failed provider result must not trigger external result retrieval")

    monkeypatch.setattr(settings, "generation_provider", "fal")
    monkeypatch.setattr(tasks.fal_client, "status", contained_status)
    monkeypatch.setattr(tasks.fal_client, "result", forbidden_provider_result)
    if mirror_state != "valid":
        # A later independent production in the SAME bounded sweep proves
        # refusal rollback does not starve a legitimate mirrored refund.
        async with _factory(db_engine)() as session:
            await as_system(session)
            session.add(Project(id=legitimate_project, user_id=user_id, title="Later eligible refund", status="generating"))
            await session.flush()
            session.add(Production(id=legitimate_production, project_id=legitimate_project,
                user_id=user_id, status="running", execution_status="running", production_type="movie"))
            await session.flush()
            budget_id = new_id("pbud")
            session.add(ProductionBudget(id=budget_id, production_id=legitimate_production,
                project_id=legitimate_project, user_id=user_id, estimated_credits=4,
                reserved_credits=4, consumed_credits=0, refunded_credits=0, status="executing"))
            session.add(Generation(id=legitimate_id, user_id=user_id, type="text_to_image",
                status="processing", model_id=model_id, provider_request_id=legitimate_request,
                production_id=legitimate_production, estimated_provider_cost_usd=0.01,
                credits_reserved=4, credits_charged=0,
                created_at=datetime(2000, 1, 1, tzinfo=UTC) + timedelta(seconds=1),
                metadata_json={"model_snapshot": {"provider": "fal"},
                    "dispatch_intent": {"status": "admitted", "provider_request_id": legitimate_request}}))
            await session.flush()
            session.add_all([
                GenerationAttempt(id=new_id("attempt"), generation_id=legitimate_id,
                    production_id=legitimate_production, user_id=user_id, attempt_number=1,
                    provider="fal", model_id=model_id, status="succeeded",
                    response_metadata={"provider_request_id": legitimate_request}),
                CreditTransaction(id=new_id("reserve"), user_id=user_id, generation_id=legitimate_id,
                    type=CreditTransactionType.GENERATION_RESERVATION, amount=-4,
                    balance_before=96, balance_after=92, description="Later eligible refund"),
                ProductionBudgetLedger(id=new_id("pbl"), production_id=legitimate_production,
                    budget_id=budget_id, user_id=user_id, type="reserve", amount=4),
            ])
            await session.execute(text('UPDATE auth."user" SET credits=92 WHERE id=:uid'), {"uid": user_id})
            await session.commit()
    await tasks.sweep_stuck_generations()

    async with _factory(db_engine)() as session:
        await as_system(session)
        balance = await CreditService(session).balance(user_id)
        refund_rows = (
            (
                await session.execute(
                    text(
                        "SELECT amount FROM core.credit_transaction WHERE generation_id=:gid AND type='GENERATION_REFUND'"
                    ),
                    {"gid": generation_id},
                )
            )
            .scalars()
            .all()
        )
        generation = await session.get(Generation, generation_id)
        budget = (
            await session.execute(
                select(ProductionBudget).where(ProductionBudget.production_id == production_id)
            )
        ).scalar_one_or_none()
        budget_refunds = (
            (
                await session.execute(
                    select(ProductionBudgetLedger.id).where(
                        ProductionBudgetLedger.production_id == production_id,
                        ProductionBudgetLedger.type == "refund",
                        ProductionBudgetLedger.reference_type == "generation",
                        ProductionBudgetLedger.reference_id == generation_id,
                    )
                )
            )
            .scalars()
            .all()
        )

    if mirror_state != "valid":
        assert balance == 96
        assert refund_rows == []
        assert generation.status == "processing"
        assert generation.metadata_json["reconciliation"]["reason"] == "financial_settlement_refused"
        if mirror_state == "missing":
            assert budget is None
            assert budget_refunds == []
        else:
            assert budget.refunded_credits == 3
            assert len(budget_refunds) == 1
        for _ in range(2):
            await tasks.sweep_stuck_generations()
            async with _factory(db_engine)() as session:
                await as_system(session)
                assert await CreditService(session).balance(user_id) == 96
                assert (await session.get(Generation, legitimate_id)).status == "refunded"
                assert (await session.execute(select(CreditTransaction.amount).where(
                    CreditTransaction.generation_id == legitimate_id,
                    CreditTransaction.type == CreditTransactionType.GENERATION_REFUND,
                ))).scalars().all() == [4]
                assert (await session.execute(select(ProductionBudgetLedger.amount).where(
                    ProductionBudgetLedger.production_id == legitimate_production,
                    ProductionBudgetLedger.type == "refund",
                    ProductionBudgetLedger.reference_id == legitimate_id,
                ))).scalars().all() == [4]
                assert (await session.execute(select(ProductionBudget.refunded_credits).where(
                    ProductionBudget.production_id == legitimate_production,
                ))).scalar_one() == 4
        return

    assert balance == 100
    assert refund_rows == [4]
    assert generation.status == "refunded"
    assert generation.error_code == "STUCK_PROVIDER_FAILED"
    assert budget.refunded_credits == 4
    assert len(budget_refunds) == 1

    # Replay and stale observations cannot create another movement.
    async with _factory(db_engine)() as session:
        await as_system(session)
        settled = await GenerationService(session).settle_reconciliation_failure(
            generation_id,
            error_code="STUCK_PROVIDER_FAILED",
            expected_status="processing",
            expected_provider_request_id=provider_request_id,
            provider_outcome="provider_terminal_failure",
        )
        assert settled is False
        await session.rollback()
    assert await _balance(db_engine, as_system, user_id) == 100


async def test_reconciliation_refund_rejects_stale_provider_observation(db_engine, as_system):
    """A cancellation/result that wins during polling prevents the old refund."""
    from app.services.generation.service import GenerationService

    user_id = await _new_user(db_engine, as_system)
    fixture = await _new_generation(db_engine, as_system, user_id, reserved=8, balance_before=100)
    stale_provider_request_id = f"fal_old_{fixture.generation_id}"
    async with _factory(db_engine)() as session:
        await as_system(session)
        generation = await session.get(Generation, fixture.generation_id)
        generation.provider_request_id = stale_provider_request_id
        generation.status = "cancellation_requested"
        generation.metadata_json = {"model_snapshot": {"provider": "fal"}}
        await session.commit()
    async with _factory(db_engine)() as session:
        await as_system(session)
        settled = await GenerationService(session).settle_reconciliation_failure(
            fixture.generation_id,
            error_code="STUCK_PROVIDER_FAILED",
            expected_status="processing",
            expected_provider_request_id=stale_provider_request_id,
            provider_outcome="provider_terminal_failure",
        )
        assert settled is False
        await session.rollback()

    assert await _balance(db_engine, as_system, user_id) == 92
    assert await _refund_rows(db_engine, as_system, fixture.generation_id) == []


async def test_rollback_leaves_no_balance_change_and_no_refund_row(db_engine, as_system):
    """Criterion 5: the refund and the balance move or revert together."""
    fixture = await _seed(db_engine, as_system)

    async with _factory(db_engine)() as session:
        await as_system(session)
        returned = await CreditService(session).refund(
            fixture.user_id,
            fixture.generation_id,
            fixture.reserved,
            "Refund: rolled back",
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
                row,
                error_message="invalid prompt",
                status_code=400,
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
            fixture.user_id,
            fixture.generation_id,
            fixture.reserved,
            "Refund: first",
        )
        await session.commit()

    async with _factory(db_engine)() as session:
        await as_system(session)
        duplicate = CreditTransaction(
            id=new_id("duplicate"),
            user_id=fixture.user_id,
            generation_id=fixture.generation_id,
            type=CreditTransactionType.GENERATION_REFUND,
            amount=fixture.reserved,
            balance_before=100,
            balance_after=100 + fixture.reserved,
            description="Refund: duplicate",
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
                fixture.user_id,
                fixture.generation_id,
                fixture.reserved + 1,
                "Refund: too much",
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
                fixture.user_id,
                fixture.generation_id,
                15,
                "Billing reconciliation",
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
        db_engine,
        as_system,
        user_id,
        reserved=8,
        balance_before=87,
    )
    second = await _new_generation(
        db_engine,
        as_system,
        user_id,
        reserved=5,
        balance_before=79,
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
        definition = (
            await session.execute(
                text(
                    "SELECT indexdef FROM pg_indexes "
                    "WHERE schemaname = 'core' AND indexname = 'uq_credit_transaction_external_reference'"
                )
            )
        ).scalar_one_or_none()

    assert definition is not None
    assert "UNIQUE" in definition
    assert "external_reference IS NOT NULL" in definition
