"""PostgreSQL race regressions for the generation -> admin-case lock order."""
from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.constants import CreditTransactionType, GenerationStatus, ProductionBudgetLedgerType
from app.core.exceptions import InvalidGenerationParamsError
from app.core.security import InternalPrincipal
from app.models.admin_review import AdminReviewCase
from app.models.credit import CreditTransaction
from app.models.generation import Generation
from app.models.generation_attempt import GenerationAttempt
from app.models.production import Production
from app.models.production_budget import ProductionBudget, ProductionBudgetLedger
from app.models.project import Project
from app.routers import admin as admin_router
from app.routers.admin import ResolveReviewRequest, resolve_review_case
from app.scheduler import tasks

pytestmark = pytest.mark.integration


def _factory(engine):
    return async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


async def _seed(engine, as_system, *, status="processing", reason="provider_submission_outcome_unknown"):
    user_id = "user_lockrace_" + uuid4().hex
    project_id = "proj_" + uuid4().hex[:24]
    production_id = "prod_" + uuid4().hex[:24]
    budget_id = "pbud_" + uuid4().hex[:24]
    generation_id = "gen_lockrace_" + uuid4().hex
    case_id = "review_lockrace_" + uuid4().hex
    request_id = "fal_lockrace_" + uuid4().hex
    attempt_id = "attempt_lockrace_" + uuid4().hex
    evidence = {
        "provider_request_id": request_id,
        "verified_provider_observation": {
            "verification": "provider_adapter_authenticated",
            "provider": "fal",
            "provider_request_id": request_id,
            "model_id": "flux-2",
            "provider_model_id": "fal-ai/flux-2",
            "attempt_id": attempt_id,
            "attempt_number": 1,
            "outcome": "provider_terminal_failure",
        },
    }
    metadata = {"reconciliation": {"status": "required", "provider_request_id": request_id}}
    if status == "cancellation_requested":
        metadata["cancellation"] = {
            "status": "requested",
            "requested_at": (datetime.now(UTC) - timedelta(hours=2)).isoformat(),
        }
    async with _factory(engine)() as session:
        await as_system(session)
        await session.execute(
            text('INSERT INTO auth."user" (id,name,email,"updatedAt",credits) VALUES (:id,:id,:email,now(),90)'),
            {"id": user_id, "email": f"{user_id}@test.local"},
        )
        await session.execute(text(
            "INSERT INTO core.ai_model (id,provider,provider_model_id,name,generation_type,pricing_unit,provider_price_usd) "
            "VALUES ('flux-2','fal','fal-ai/flux-2','Flux','text_to_image','image',0.01) "
            "ON CONFLICT (id) DO UPDATE SET provider=EXCLUDED.provider, provider_model_id=EXCLUDED.provider_model_id"
        ))
        session.add(Project(
            id=project_id, user_id=user_id, title="Admin lock race", status="generating",
            aspect_ratio="16:9", resolution="720p",
        ))
        await session.flush()
        session.add(Production(
            id=production_id, project_id=project_id, user_id=user_id,
            status="running", execution_status="running",
        ))
        await session.flush()
        session.add(ProductionBudget(
            id=budget_id, production_id=production_id, project_id=project_id, user_id=user_id,
            estimated_credits=10, reserved_credits=10, consumed_credits=0, refunded_credits=0,
            status="reserved",
        ))
        await session.flush()
        await session.execute(text(
            "INSERT INTO core.generation (id,user_id,type,status,model_id,provider_request_id,credits_reserved,"
            "credits_charged,estimated_provider_cost_usd,metadata_json,created_at,project_id,production_id) "
            "VALUES (:gid,:uid,'text_to_video',:status,'flux-2',:rid,10,0,0.01,CAST(:meta AS json),:created,:pid,:prodid)"
        ), {"gid": generation_id, "uid": user_id, "status": status, "rid": request_id,
            "meta": json.dumps(metadata), "created": datetime(1900, 1, 1, tzinfo=UTC),
            "pid": project_id, "prodid": production_id})
        session.add(GenerationAttempt(
            id=attempt_id,
            generation_id=generation_id,
            production_id=production_id,
            user_id=user_id,
            attempt_number=1,
            provider="fal",
            model_id="flux-2",
            status="succeeded",
            response_metadata={"provider_request_id": request_id},
        ))
        session.add_all([
            CreditTransaction(
                id="credit_lockrace_" + uuid4().hex,
                user_id=user_id,
                generation_id=generation_id,
                type=CreditTransactionType.GENERATION_RESERVATION,
                amount=-10,
                balance_before=100,
                balance_after=90,
                description="Synthetic production generation reservation",
            ),
            ProductionBudgetLedger(
                id="pbl_lockrace_" + uuid4().hex,
                production_id=production_id,
                budget_id=budget_id,
                user_id=user_id,
                type=ProductionBudgetLedgerType.RESERVE,
                amount=10,
                reference_type="generation",
                reference_id=generation_id,
            ),
        ])
        await session.execute(text(
            "INSERT INTO core.admin_review_case (id,generation_id,user_id,provider,status,reason,evidence_json) "
            "VALUES (:cid,:gid,:uid,'fal','open',:reason,CAST(:evidence AS json))"
        ), {"cid": case_id, "gid": generation_id, "uid": user_id, "reason": reason,
            "evidence": json.dumps(evidence)})
        await session.commit()
    return user_id, generation_id, case_id, request_id


def _pause_after_generation_lock(session, locked, release, *, enabled=True):
    """Pause the real execution path after it owns the contested first lock."""
    execute = session.execute
    async def wrapped(statement, *args, **kwargs):
        result = await execute(statement, *args, **kwargs)
        sql = str(statement).lower()
        if enabled and "for update" in sql and "generation" in sql:
            if not locked.is_set():
                locked.set()
                await asyncio.wait_for(release.wait(), timeout=5)
        return result
    session.execute = wrapped


async def _race(engine, as_system, *, scheduler_first: bool):
    user_id, generation_id, case_id, request_id = await _seed(engine, as_system)
    scheduler_locked, admin_locked = asyncio.Event(), asyncio.Event()
    release_scheduler, release_admin = asyncio.Event(), asyncio.Event()
    scheduler_session = _factory(engine)()
    admin_session = _factory(engine)()
    await as_system(scheduler_session)
    await as_system(admin_session)
    _pause_after_generation_lock(scheduler_session, scheduler_locked, release_scheduler, enabled=scheduler_first)
    _pause_after_generation_lock(admin_session, admin_locked, release_admin, enabled=not scheduler_first)
    principal = InternalPrincipal(user_id="admin_lockrace", role="admin")

    async def run_scheduler():
        return await tasks._queue_provider_result_review(
            scheduler_session, generation_id, "fal-ai/flux-2", request_id, "synthetic missing output",
        )

    async def run_admin():
        return await resolve_review_case(
            case_id,
            ResolveReviewRequest(decision="provider_failed", reason="Provider failure verified by inert test evidence",
                                 provider_request_id=request_id),
            principal,
            admin_session,
        )

    try:
        if scheduler_first:
            scheduler_task = asyncio.create_task(run_scheduler())
            await asyncio.wait_for(scheduler_locked.wait(), timeout=3)
            admin_task = asyncio.create_task(run_admin())
            await asyncio.sleep(0.1)
            assert not admin_task.done(), "admin transaction must contend on generation lock"
            release_scheduler.set()
        else:
            admin_task = asyncio.create_task(run_admin())
            await asyncio.wait_for(admin_locked.wait(), timeout=3)
            scheduler_task = asyncio.create_task(run_scheduler())
            await asyncio.sleep(0.1)
            assert not scheduler_task.done(), "scheduler transaction must contend on generation lock"
            release_admin.set()
        results = await asyncio.wait_for(asyncio.gather(scheduler_task, admin_task), timeout=8)
        assert results[1]["decision"] == "provider_failed"
    finally:
        release_scheduler.set()
        release_admin.set()
        await scheduler_session.close()
        await admin_session.close()

    async with _factory(engine)() as verify:
        await as_system(verify)
        generation = await verify.get(Generation, generation_id)
        case = await verify.get(AdminReviewCase, case_id)
        assert generation.production_id is not None, "race must exercise a production-linked generation"
        budget = (await verify.execute(select(ProductionBudget).where(
            ProductionBudget.production_id == generation.production_id,
        ))).scalar_one()
        balance = (await verify.execute(text('SELECT credits FROM auth."user" WHERE id=:uid'), {"uid": user_id})).scalar_one()
        refunds = (await verify.execute(text(
            "SELECT count(*) FROM core.credit_transaction WHERE generation_id=:gid AND type='GENERATION_REFUND'"
        ), {"gid": generation_id})).scalar_one()
        reservation_amount = (await verify.execute(text(
            "SELECT coalesce(sum(amount),0) FROM core.credit_transaction WHERE generation_id=:gid "
            "AND type='GENERATION_RESERVATION'"
        ), {"gid": generation_id})).scalar_one()
        refund_amount = (await verify.execute(text(
            "SELECT coalesce(sum(amount),0) FROM core.credit_transaction WHERE generation_id=:gid "
            "AND type='GENERATION_REFUND'"
        ), {"gid": generation_id})).scalar_one()
        case_count = (await verify.execute(text(
            "SELECT count(*) FROM core.admin_review_case WHERE generation_id=:gid"
        ), {"gid": generation_id})).scalar_one()
        events = (await verify.execute(text(
            "SELECT count(*) FROM core.admin_review_event WHERE case_id=:cid AND action='case_resolved'"
        ), {"cid": case_id})).scalar_one()
        budget_refunds = (await verify.execute(text(
            "SELECT count(*) FROM core.production_budget_ledger "
            "WHERE production_id=:pid AND type='refund' AND reference_type='generation' "
            "AND reference_id=:gid AND amount=10"
        ), {"pid": generation.production_id, "gid": generation_id})).scalar_one()
        budget_other_refunds = (await verify.execute(text(
            "SELECT count(*) FROM core.production_budget_ledger "
            "WHERE production_id=:pid AND type='refund'"
        ), {"pid": generation.production_id})).scalar_one()
        budget_reservations = (await verify.execute(text(
            "SELECT count(*) FROM core.production_budget_ledger "
            "WHERE production_id=:pid AND type='reserve' AND reference_type='generation' "
            "AND reference_id=:gid AND amount=10"
        ), {"pid": generation.production_id, "gid": generation_id})).scalar_one()
    assert generation.status == GenerationStatus.REFUNDED
    assert case.status == "resolved" and case.decision == "provider_failed"
    assert balance == 100 and refunds == 1 and reservation_amount == -10 and refund_amount == 10
    assert events == 1 and case_count == 1
    assert budget.reserved_credits == 10 and budget.refunded_credits == 10
    assert budget_refunds == budget_other_refunds == budget_reservations == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("scheduler_first", [True, False])
async def test_scheduler_result_recovery_and_admin_refund_use_one_lock_order(
    db_engine, as_system, scheduler_first,
):
    await _race(db_engine, as_system, scheduler_first=scheduler_first)


@pytest.mark.asyncio
async def test_admin_resolution_rejects_terminal_generation_without_financial_effect(db_engine, as_system):
    user_id, generation_id, case_id, request_id = await _seed(db_engine, as_system, status="refunded")
    async with _factory(db_engine)() as session:
        await as_system(session)
        with pytest.raises(InvalidGenerationParamsError):
            await resolve_review_case(
                case_id,
                ResolveReviewRequest(decision="provider_failed", reason="Terminal generation must be rejected safely",
                                     provider_request_id=request_id),
                InternalPrincipal(user_id="admin_lockrace", role="admin"), session,
            )
        await session.rollback()
    async with _factory(db_engine)() as verify:
        await as_system(verify)
        balance = (await verify.execute(text('SELECT credits FROM auth."user" WHERE id=:uid'), {"uid": user_id})).scalar_one()
        refunds = (await verify.execute(text(
            "SELECT count(*) FROM core.credit_transaction WHERE generation_id=:gid AND type='GENERATION_REFUND'"
        ), {"gid": generation_id})).scalar_one()
    assert balance == 90 and refunds == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("admin_first", [True, False])
async def test_cancellation_review_recovery_and_admin_resolution_do_not_deadlock(
    db_engine, as_system, monkeypatch, admin_first,
):
    user_id, generation_id, case_id, request_id = await _seed(
        db_engine, as_system, status="cancellation_requested", reason="cancellation_unresolved",
    )
    scheduler_session = _factory(db_engine)()
    admin_session = _factory(db_engine)()
    await as_system(scheduler_session)
    await as_system(admin_session)
    scheduler_locked, admin_locked = asyncio.Event(), asyncio.Event()
    release_scheduler, release_admin = asyncio.Event(), asyncio.Event()
    _pause_after_generation_lock(scheduler_session, scheduler_locked, release_scheduler, enabled=not admin_first)
    _pause_after_generation_lock(admin_session, admin_locked, release_admin, enabled=admin_first)

    @asynccontextmanager
    async def isolated_scheduler_session():
        yield scheduler_session

    monkeypatch.setattr(tasks, "system_session", isolated_scheduler_session)
    principal = InternalPrincipal(user_id="admin_lockrace", role="admin")

    async def scheduler():
        return await tasks._queue_unresolved_cancellation_review(generation_id)

    async def admin():
        return await resolve_review_case(
            case_id,
            ResolveReviewRequest(decision="provider_failed", reason="Verified terminal provider failure on cancellation",
                                 provider_request_id=request_id),
            principal, admin_session,
        )

    try:
        if admin_first:
            admin_task = asyncio.create_task(admin())
            await asyncio.wait_for(admin_locked.wait(), timeout=3)
            scheduler_task = asyncio.create_task(scheduler())
            await asyncio.sleep(0.1)
            assert not scheduler_task.done()
            release_admin.set()
        else:
            scheduler_task = asyncio.create_task(scheduler())
            await asyncio.wait_for(scheduler_locked.wait(), timeout=3)
            admin_task = asyncio.create_task(admin())
            await asyncio.sleep(0.1)
            assert not admin_task.done()
            release_scheduler.set()
        await asyncio.wait_for(asyncio.gather(scheduler_task, admin_task), timeout=8)
    finally:
        release_scheduler.set()
        release_admin.set()
        await scheduler_session.close()
        await admin_session.close()

    async with _factory(db_engine)() as verify:
        await as_system(verify)
        generation = await verify.get(Generation, generation_id)
        case = await verify.get(AdminReviewCase, case_id)
        balance = (await verify.execute(text('SELECT credits FROM auth."user" WHERE id=:uid'), {"uid": user_id})).scalar_one()
        refunds = (await verify.execute(text(
            "SELECT count(*) FROM core.credit_transaction WHERE generation_id=:gid AND type='GENERATION_REFUND'"
        ), {"gid": generation_id})).scalar_one()
        case_count = (await verify.execute(text(
            "SELECT count(*) FROM core.admin_review_case WHERE generation_id=:gid"
        ), {"gid": generation_id})).scalar_one()
        resolution_events = (await verify.execute(text(
            "SELECT count(*) FROM core.admin_review_event WHERE case_id=:cid AND action='case_resolved'"
        ), {"cid": case_id})).scalar_one()
        budget = (await verify.execute(select(ProductionBudget).where(
            ProductionBudget.production_id == generation.production_id,
        ))).scalar_one()
        budget_refunds = (await verify.execute(text(
            "SELECT count(*) FROM core.production_budget_ledger WHERE production_id=:pid AND type='refund' "
            "AND reference_type='generation' AND reference_id=:gid AND amount=10"
        ), {"pid": generation.production_id, "gid": generation_id})).scalar_one()
    assert generation.status == GenerationStatus.REFUNDED
    assert case.status == "resolved" and case.decision == "provider_failed"
    assert balance == 100 and refunds == 1 and case_count == 1 and resolution_events == 1
    assert budget.reserved_credits == 10 and budget.refunded_credits == 10 and budget_refunds == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("admin_first", [True, False])
async def test_provider_observation_and_scheduler_recovery_use_one_lock_order(
    db_engine, as_system, monkeypatch, admin_first,
):
    _user, generation_id, case_id, request_id = await _seed(db_engine, as_system)
    from types import SimpleNamespace
    from app.core.config import settings
    from app.routers.admin import observe_review_case_provider_status

    monkeypatch.setattr(settings, "generation_provider", "fal")
    monkeypatch.setattr(settings, "fal_key", "inert-lockrace-key")
    monkeypatch.setattr(
        "app.routers.admin.fal_client.status",
        lambda *_args, **_kwargs: SimpleNamespace(status="IN_PROGRESS", request_id=request_id),
        raising=False,
    )
    scheduler_session = _factory(db_engine)()
    admin_session = _factory(db_engine)()
    await as_system(scheduler_session)
    await as_system(admin_session)
    scheduler_locked, admin_locked = asyncio.Event(), asyncio.Event()
    release_scheduler, release_admin = asyncio.Event(), asyncio.Event()
    _pause_after_generation_lock(scheduler_session, scheduler_locked, release_scheduler, enabled=not admin_first)
    _pause_after_generation_lock(admin_session, admin_locked, release_admin, enabled=admin_first)

    async def scheduler():
        return await tasks._queue_provider_result_review(
            scheduler_session, generation_id, "fal-ai/flux-2", request_id, "synthetic missing output",
        )

    async def admin():
        return await observe_review_case_provider_status(
            case_id, InternalPrincipal(user_id="admin_lockrace", role="admin"), admin_session,
        )

    try:
        if admin_first:
            admin_task = asyncio.create_task(admin())
            await asyncio.wait_for(admin_locked.wait(), timeout=3)
            scheduler_task = asyncio.create_task(scheduler())
            await asyncio.sleep(0.1)
            assert not scheduler_task.done()
            release_admin.set()
        else:
            scheduler_task = asyncio.create_task(scheduler())
            await asyncio.wait_for(scheduler_locked.wait(), timeout=3)
            admin_task = asyncio.create_task(admin())
            await asyncio.sleep(0.1)
            assert not admin_task.done()
            release_scheduler.set()
        await asyncio.wait_for(asyncio.gather(scheduler_task, admin_task), timeout=8)
    finally:
        release_scheduler.set()
        release_admin.set()
        await scheduler_session.close()
        await admin_session.close()

    async with _factory(db_engine)() as verify:
        await as_system(verify)
        generation = await verify.get(Generation, generation_id)
        case = await verify.get(AdminReviewCase, case_id)
        refunds = (await verify.execute(text(
            "SELECT count(*) FROM core.credit_transaction WHERE generation_id=:gid AND type='GENERATION_REFUND'"
        ), {"gid": generation_id})).scalar_one()
        observations = (await verify.execute(text(
            "SELECT count(*) FROM core.admin_review_event WHERE case_id=:cid AND action='provider_status_observed'"
        ), {"cid": case_id})).scalar_one()
        budget = (await verify.execute(select(ProductionBudget).where(
            ProductionBudget.production_id == generation.production_id,
        ))).scalar_one()
        budget_ledger = (await verify.execute(text(
            "SELECT count(*) FROM core.production_budget_ledger WHERE production_id=:pid"
        ), {"pid": generation.production_id})).scalar_one()
    assert generation.status == GenerationStatus.PROCESSING
    assert case.status == "open"
    assert case.evidence_json["verified_provider_observation"]["provider_request_id"] == request_id
    assert refunds == 0 and observations == 1
    assert budget.reserved_credits == 10 and budget.refunded_credits == 0 and budget_ledger == 1


@pytest.mark.asyncio
async def test_original_opposite_lock_order_is_detected_by_postgres_deadlock_detector(db_engine, as_system):
    """Sensitivity check: the pre-fix case->generation order deadlocks against scheduler order."""
    _user, generation_id, case_id, _request_id = await _seed(db_engine, as_system)
    factory = _factory(db_engine)
    scheduler = factory()
    admin = factory()
    await as_system(scheduler)
    await as_system(admin)
    generation_locked, case_locked = asyncio.Event(), asyncio.Event()

    async def scheduler_old_order():
        try:
            await scheduler.execute(text("SELECT id FROM core.generation WHERE id=:id FOR UPDATE"), {"id": generation_id})
            generation_locked.set()
            await asyncio.wait_for(case_locked.wait(), timeout=3)
            await scheduler.execute(text("SELECT id FROM core.admin_review_case WHERE id=:id FOR UPDATE"), {"id": case_id})
            await scheduler.commit()
            return "committed"
        except Exception as exc:  # noqa: BLE001 - capture PostgreSQL's expected deadlock victim
            await scheduler.rollback()
            return getattr(getattr(exc, "orig", None), "sqlstate", None) or getattr(exc, "sqlstate", None)

    async def admin_old_order():
        await asyncio.wait_for(generation_locked.wait(), timeout=3)
        try:
            await admin.execute(text("SELECT id FROM core.admin_review_case WHERE id=:id FOR UPDATE"), {"id": case_id})
            case_locked.set()
            await admin.execute(text("SELECT id FROM core.generation WHERE id=:id FOR UPDATE"), {"id": generation_id})
            await admin.commit()
            return "committed"
        except Exception as exc:  # noqa: BLE001
            await admin.rollback()
            return getattr(getattr(exc, "orig", None), "sqlstate", None) or getattr(exc, "sqlstate", None)

    try:
        outcomes = await asyncio.wait_for(asyncio.gather(scheduler_old_order(), admin_old_order()), timeout=8)
    finally:
        await scheduler.close()
        await admin.close()
    assert "40P01" in outcomes, f"opposite lock order should be caught as a deadlock: {outcomes}"


@pytest.mark.asyncio
async def test_restoring_old_admin_helper_order_deadlocks_real_application_paths(
    db_engine, as_system, monkeypatch,
):
    """Mutation sensitivity: the real route/scheduler paths fail with old case->generation order."""
    user_id, generation_id, case_id, request_id = await _seed(db_engine, as_system)
    factory = _factory(db_engine)
    scheduler_session, admin_session = factory(), factory()
    await as_system(scheduler_session)
    await as_system(admin_session)
    scheduler_locked, case_locked = asyncio.Event(), asyncio.Event()
    release_scheduler = asyncio.Event()

    async def old_case_first_helper(session, target_case_id):
        case = (await session.execute(
            select(AdminReviewCase).where(AdminReviewCase.id == target_case_id).with_for_update()
        )).scalar_one_or_none()
        if case is None:
            return None, None
        case_locked.set()
        generation = (await session.execute(
            select(Generation).where(Generation.id == case.generation_id).with_for_update()
        )).scalar_one_or_none()
        return case, generation

    monkeypatch.setattr(admin_router, "_lock_generation_then_review_case", old_case_first_helper)
    _pause_after_generation_lock(scheduler_session, scheduler_locked, release_scheduler)

    async def scheduler_path():
        return await tasks._queue_provider_result_review(
            scheduler_session, generation_id, "fal-ai/flux-2", request_id, "synthetic missing output",
        )

    async def admin_path():
        return await resolve_review_case(
            case_id,
            ResolveReviewRequest(decision="provider_failed", reason="Verified provider failure during mutation test",
                                 provider_request_id=request_id),
            InternalPrincipal(user_id="admin_mutation", role="admin"),
            admin_session,
        )

    try:
        scheduler_task = asyncio.create_task(scheduler_path())
        await asyncio.wait_for(scheduler_locked.wait(), timeout=3)
        admin_task = asyncio.create_task(admin_path())
        await asyncio.wait_for(case_locked.wait(), timeout=3)
        release_scheduler.set()
        outcomes = await asyncio.wait_for(
            asyncio.gather(scheduler_task, admin_task, return_exceptions=True), timeout=8,
        )
        sqlstates = {
            getattr(getattr(outcome, "orig", None), "sqlstate", None)
            for outcome in outcomes if isinstance(outcome, BaseException)
        }
        assert "40P01" in sqlstates, f"restored application lock order should deadlock: {outcomes!r}"
    finally:
        release_scheduler.set()
        await scheduler_session.close()
        await admin_session.close()

    async with factory() as verify:
        await as_system(verify)
        generation = await verify.get(Generation, generation_id)
        case = await verify.get(AdminReviewCase, case_id)
        balance = (await verify.execute(text('SELECT credits FROM auth."user" WHERE id=:uid'), {"uid": user_id})).scalar_one()
        refund_count = (await verify.execute(text(
            "SELECT count(*) FROM core.credit_transaction WHERE generation_id=:gid AND type='GENERATION_REFUND'"
        ), {"gid": generation_id})).scalar_one()
        budget = (await verify.execute(select(ProductionBudget).where(
            ProductionBudget.production_id == generation.production_id,
        ))).scalar_one()
        budget_refunds = (await verify.execute(text(
            "SELECT count(*) FROM core.production_budget_ledger WHERE production_id=:pid AND type='refund'"
        ), {"pid": generation.production_id})).scalar_one()
        case_count = (await verify.execute(text(
            "SELECT count(*) FROM core.admin_review_case WHERE generation_id=:gid"
        ), {"gid": generation_id})).scalar_one()
    assert case_count == 1
    if generation.status == GenerationStatus.REFUNDED:
        assert case.status == "resolved" and balance == 100 and refund_count == 1
        assert budget.refunded_credits == 10 and budget_refunds == 1
    else:
        assert generation.status == GenerationStatus.PROCESSING
        assert case.status == "open" and balance == 90 and refund_count == 0
        assert budget.refunded_credits == 0 and budget_refunds == 0
