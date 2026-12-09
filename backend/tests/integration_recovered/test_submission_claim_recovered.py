"""PostgreSQL-backed proof for the submission claim and scene idempotency.

The offline suite (`tests/test_worker_claims.py`) proves the claim's control
flow against an in-memory FOR UPDATE model. These tests prove the property
that only the database can: two independent sessions serialize on the row
lock, the second sees the committed claim, and only one provider submission
happens. They also prove that a repeated scene idempotency key returns the
first generation without reserving credits twice, and that two invocations of
the real SCENE task path produce one generation, one reservation, and one
queue hand-off.

Run against the disposable database only:
    TEST_DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:55432/vividgen_test \
      pytest tests/integration_recovered/test_submission_claim_recovered.py -m integration -q
"""
from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from datetime import UTC, datetime

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import settings
from app.core.constants import (
    ProductionStatus,
    ProductionTaskStatus,
    ProductionTaskType,
    ShotStatus,
)
from app.models.production import Production
from app.models.production_budget import ProductionBudget, ProductionBudgetLedger
from app.models.production_task import ProductionTask
from app.models.admin_review import AdminReviewCase, AdminReviewEvent
from app.models.generation import Generation
from app.models.project import Project, Shot
from app.services.generation.service import GenerationService
from app.services.movie.service import MovieService
from app.services.production.budget_service import ProductionBudgetService
from app.services.providers.base import ProviderSubmission

from .conftest import new_id

pytestmark = pytest.mark.integration


def _factory(engine):
    return async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


async def _new_user(engine, as_system, *, credits: int = 100) -> str:
    user_id = new_id("user")
    async with _factory(engine)() as session:
        await as_system(session)
        await session.execute(
            text('INSERT INTO auth."user" (id, name, email, credits) VALUES (:id, :name, :email, :credits)'),
            {"id": user_id, "name": user_id, "email": f"{user_id}@test.local", "credits": credits},
        )
        await session.commit()
    return user_id


async def _new_queued_generation(engine, as_system, user_id: str) -> str:
    generation_id = new_id("gen")
    async with _factory(engine)() as session:
        await as_system(session)
        await session.execute(
            text(
                "INSERT INTO core.generation "
                "(id, user_id, type, status, model_id, credits_reserved, estimated_provider_cost_usd, metadata_json) "
                "VALUES (:gid, :uid, 'text_to_image', 'queued', 'flux-2', 0, 0, CAST(:metadata AS json))"
            ),
                            # Shaped like a row written by GenerationService.create after
                # T05: submission requires the pinned endpoint and approval.
                {"gid": generation_id, "uid": user_id, "metadata": json.dumps({
                    "num_images": 1,
                    "quality_mode": "medium",
                    "model_snapshot": {"model_id": "flux-2", "provider_model_id": "fal-ai/flux-2"},
                    "approval_snapshot": {
                        "version": "v1", "approved_credits": 0, "approved_model_id": "flux-2",
                    },
                })},
        )
        await session.commit()
    return generation_id


async def _generation_row(engine, as_system, generation_id: str):
    async with _factory(engine)() as session:
        await as_system(session)
        return (await session.execute(
            text(
                "SELECT status, provider_request_id, metadata_json "
                "FROM core.generation WHERE id = :gid"
            ),
            {"gid": generation_id},
        )).one()


@pytest.mark.asyncio
async def test_two_real_sessions_submit_one_provider_request(db_engine, as_system):
    user_id = await _new_user(db_engine, as_system)
    generation_id = await _new_queued_generation(db_engine, as_system, user_id)
    calls: list[str] = []
    expected_request_id = new_id("fal-claim")
    entered = asyncio.Event()
    gate = asyncio.Event()

    async def provider(**kwargs):
        calls.append(kwargs["model"]["id"])
        entered.set()
        await gate.wait()
        return ProviderSubmission(provider_request_id=expected_request_id, raw={})

    async def first_worker():
        async with _factory(db_engine)() as session:
            await as_system(session)
            service = GenerationService(session)
            service._submit_to_provider = provider
            await service.submit_queued(generation_id)

    first = asyncio.create_task(first_worker())
    await asyncio.wait_for(entered.wait(), timeout=10)

    # The first session has committed its claim and is inside the provider
    # call. The second session must return without reaching the provider.
    async with _factory(db_engine)() as session:
        await as_system(session)
        service = GenerationService(session)
        service._submit_to_provider = provider
        await asyncio.wait_for(service.submit_queued(generation_id), timeout=10)

    gate.set()
    await asyncio.wait_for(first, timeout=10)

    status, actual_request_id, metadata = await _generation_row(db_engine, as_system, generation_id)
    assert calls == ["flux-2"]
    assert status == "processing"
    assert actual_request_id == expected_request_id
    assert "submission_claim" not in (metadata or {})


@pytest.mark.asyncio
async def test_repeated_scene_idempotency_key_creates_one_generation(
    db_engine, as_system, monkeypatch,
):
    """The unique (user_id, idempotency_key) index is the duplicate-dispatch guard."""
    user_id = await _new_user(db_engine, as_system, credits=100)
    key = f"scene:{new_id('attempt')}"
    enqueued: list[str] = []

    async def fake_enqueue(generation_id: str) -> None:
        enqueued.append(generation_id)

    monkeypatch.setattr(settings, "generation_provider", "fake")
    monkeypatch.setattr("app.jobs.queue.enqueue_generation_submission", fake_enqueue)

    responses = []
    for _ in range(2):
        async with _factory(db_engine)() as session:
            await as_system(session)
            response = await GenerationService(session).create(
                user_id=user_id,
                generation_type="text_to_image",
                model_id="flux-2",
                prompt="a lighthouse at dusk",
                idempotency_key=key,
            )
            responses.append(response)

    async with _factory(db_engine)() as session:
        await as_system(session)
        count = (await session.execute(
            text("SELECT count(*) FROM core.generation WHERE user_id = :uid AND idempotency_key = :key"),
            {"uid": user_id, "key": key},
        )).scalar_one()
        balance = (await session.execute(
            text('SELECT credits FROM auth."user" WHERE id = :uid'), {"uid": user_id},
        )).scalar_one()

    assert count == 1
    assert responses[0].id == responses[1].id
    assert enqueued == [responses[0].id]
    assert balance == 100 - responses[0].credits_reserved


async def _seed_running_scene(engine, as_system, user_id: str):
    """Create the smallest real Project -> Production -> Shot -> SCENE task."""
    async with _factory(engine)() as session:
        await as_system(session)
        now = datetime.now(UTC)
        project_id = new_id("proj")
        production_id = new_id("prod")
        shot_id = new_id("shot")
        task_id = new_id("task")

        project = Project(
            id=project_id, user_id=user_id, title="Scene dispatch test",
            status="generating", aspect_ratio="16:9", resolution="720p",
        )
        session.add(project)
        await session.flush()
        production = Production(
            id=production_id, project_id=project_id, user_id=user_id,
            status=ProductionStatus.RUNNING, planning_status="approved",
            execution_status=ProductionStatus.RUNNING, production_type="movie",
            started_at=now,
        )
        session.add(production)
        await session.flush()
        project.current_production_id = production_id

        shot = Shot(
            id=shot_id, project_id=project_id, production_id=production_id,
            order_index=0, status=ShotStatus.QUEUED, scene_number=1,
            prompt="a lighthouse at dusk", duration_seconds=5, character_ids=[],
            model_id="wan-2.2-ti2v-5b", generation_history=[],
        )
        session.add(shot)
        await session.flush()
        session.add(ProductionTask(
            id=task_id, production_id=production_id, project_id=project_id, user_id=user_id,
            type=ProductionTaskType.SCENE, scene_number=1,
            status=ProductionTaskStatus.RUNNING, shot_id=shot_id, started_at=now,
        ))
        await session.commit()
    return project_id, task_id


@pytest.mark.asyncio
async def test_duplicate_real_scene_dispatch_creates_one_generation(
    db_engine, as_system, monkeypatch,
):
    """Re-delivery of the same SCENE task must not create or reserve twice.

    This calls the production job function itself (not a fake submission), so
    it covers task loading, shot/production lookup, idempotency-key derivation,
    `MovieService._submit_generation_for`, `GenerationService.create`, credit
    reservation, and the queue hand-off. Only the session factory and the
    external queue sink are substituted; both remain backed by the disposable
    test database/configuration.
    """
    import app.jobs.production as production_jobs

    user_id = await _new_user(db_engine, as_system, credits=1000)
    project_id, task_id = await _seed_running_scene(db_engine, as_system, user_id)
    enqueued: list[str] = []

    async def fake_enqueue(generation_id: str) -> None:
        enqueued.append(generation_id)

    @asynccontextmanager
    async def test_system_session():
        async with _factory(db_engine)() as session:
            await as_system(session)
            yield session

    monkeypatch.setattr(settings, "generation_provider", "fake")
    monkeypatch.setattr("app.jobs.queue.enqueue_generation_submission", fake_enqueue)
    monkeypatch.setattr(production_jobs, "system_session", test_system_session)

    await production_jobs.run_scene_task({}, task_id)
    await production_jobs.run_scene_task({}, task_id)

    async with _factory(db_engine)() as session:
        await as_system(session)
        generations = (await session.execute(
            text(
                "SELECT id, status, credits_reserved FROM core.generation "
                "WHERE project_id = :pid ORDER BY created_at"
            ),
            {"pid": project_id},
        )).all()
        reservations = (await session.execute(
            text(
                "SELECT ct.generation_id, ct.amount FROM core.credit_transaction ct "
                "JOIN core.generation g ON g.id = ct.generation_id "
                "WHERE g.project_id = :pid AND ct.type = 'GENERATION_RESERVATION'"
            ),
            {"pid": project_id},
        )).all()
        task_status, shot_status, shot_generation_id = (await session.execute(
            text(
                "SELECT t.status, s.status, s.generation_id "
                "FROM core.production_task t JOIN core.shot s ON s.id = t.shot_id "
                "WHERE t.id = :tid"
            ),
            {"tid": task_id},
        )).one()
        balance = (await session.execute(
            text('SELECT credits FROM auth."user" WHERE id = :uid'), {"uid": user_id},
        )).scalar_one()

    assert len(generations) == 1, "duplicate dispatch created a second generation"
    generation = generations[0]
    assert len(reservations) == 1, "duplicate dispatch reserved credits twice"
    assert reservations[0].generation_id == generation.id
    assert reservations[0].amount == -generation.credits_reserved
    assert balance == 1000 - generation.credits_reserved
    assert enqueued == [generation.id]

    # The webhook has not fired, so the task is still awaiting work; the shot
    # points at the one generation that will complete it.
    assert task_status == ProductionTaskStatus.RUNNING
    assert shot_status == ShotStatus.PROCESSING
    assert shot_generation_id == generation.id
    assert generation.status == "queued"


@pytest.mark.asyncio
async def test_active_shot_replays_and_completed_shot_can_start_new_action(
    db_engine, as_system, monkeypatch,
):
    user_id = await _new_user(db_engine, as_system, credits=1000)
    project_id, task_id = await _seed_running_scene(db_engine, as_system, user_id)
    del task_id
    enqueued: list[str] = []

    async def fake_enqueue(generation_id: str) -> None:
        enqueued.append(generation_id)

    monkeypatch.setattr(settings, "generation_provider", "fake")
    monkeypatch.setattr("app.jobs.queue.enqueue_generation_submission", fake_enqueue)

    async with _factory(db_engine)() as session:
        await as_system(session)
        shot_id = (await session.execute(
            text("SELECT id FROM core.shot WHERE project_id = :pid"), {"pid": project_id},
        )).scalar_one()
        key = f"shot:{new_id('attempt')}"
        first = await MovieService(session).submit_shot(user_id, project_id, shot_id, idempotency_key=key)
        first_id = first.generation_id

    async with _factory(db_engine)() as session:
        await as_system(session)
        repeated_submit = await MovieService(session).submit_shot(user_id, project_id, shot_id, idempotency_key=key)
        repeated_regenerate = await MovieService(session).regenerate_shot(
            user_id, project_id, shot_id, idempotency_key=key,
        )
        assert repeated_submit.generation_id == first_id
        assert repeated_regenerate.generation_id == first_id

    async with _factory(db_engine)() as session:
        await as_system(session)
        await session.execute(text("UPDATE core.generation SET status = 'completed' WHERE id = :gid"), {"gid": first_id})
        await session.execute(text("UPDATE core.shot SET status = 'completed' WHERE id = :sid"), {"sid": shot_id})
        await session.commit()

    async with _factory(db_engine)() as session:
        await as_system(session)
        new_action = await MovieService(session).regenerate_shot(
            user_id, project_id, shot_id, idempotency_key=f"shot:{new_id('attempt')}",
        )
        assert new_action.generation_id != first_id

    async with _factory(db_engine)() as session:
        await as_system(session)
        count = (await session.execute(
            text("SELECT count(*) FROM core.generation WHERE project_id = :pid"), {"pid": project_id},
        )).scalar_one()
        reservation_count = (await session.execute(
            text("SELECT count(*) FROM core.credit_transaction WHERE generation_id IN (SELECT id FROM core.generation WHERE project_id = :pid) AND type = 'GENERATION_RESERVATION'"),
            {"pid": project_id},
        )).scalar_one()

    assert count == 2
    assert reservation_count == 2
    assert enqueued == [first_id, new_action.generation_id]


@pytest.mark.asyncio
async def test_concurrent_production_budget_reserve_records_one_reservation(
    db_engine, as_system,
):
    user_id = await _new_user(db_engine, as_system, credits=1000)
    project_id = new_id("proj")
    production_id = new_id("prod")
    budget_id = new_id("pbud")
    async with _factory(db_engine)() as session:
        await as_system(session)
        session.add(Project(
            id=project_id, user_id=user_id, title="Budget concurrency", status="approved",
            aspect_ratio="16:9", resolution="720p",
        ))
        await session.flush()
        session.add(Production(
            id=production_id, project_id=project_id, user_id=user_id,
            status=ProductionStatus.APPROVED, planning_status="approved",
            execution_status="approved", production_type="movie",
        ))
        await session.flush()
        session.add(ProductionBudget(
            id=budget_id, production_id=production_id, project_id=project_id,
            user_id=user_id, estimated_credits=240, reserved_credits=0,
            consumed_credits=0, refunded_credits=0, status="estimated",
        ))
        await session.commit()

    async def reserve_once():
        async with _factory(db_engine)() as session:
            await as_system(session)
            budget = await ProductionBudgetService(session).reserve(production_id)
            return budget.reserved_credits, budget.status

    outcomes = await asyncio.gather(reserve_once(), reserve_once())
    async with _factory(db_engine)() as session:
        await as_system(session)
        ledger = (await session.execute(
            select(ProductionBudgetLedger).where(
                ProductionBudgetLedger.production_id == production_id,
                ProductionBudgetLedger.type == "reserve",
            )
        )).scalars().all()
        budget = await session.get(ProductionBudget, budget_id)

    assert outcomes == [(240, "reserved"), (240, "reserved")]
    assert len(ledger) == 1
    assert ledger[0].amount == 240
    assert budget.reserved_credits == 240

    async with _factory(db_engine)() as session:
        await as_system(session)
        await session.execute(
            text("UPDATE core.production_budget SET status = 'failed' WHERE id = :bid"),
            {"bid": budget_id},
        )
        await session.commit()

    async def resume_once():
        async with _factory(db_engine)() as session:
            await as_system(session)
            budget = await ProductionBudgetService(session).resume_after_failure(
                production_id, additional_estimated_credits=80,
            )
            await session.commit()
            return budget.reserved_credits, budget.status

    resumes = await asyncio.gather(resume_once(), resume_once())
    async with _factory(db_engine)() as session:
        await as_system(session)
        reserve_entries = (await session.execute(
            select(ProductionBudgetLedger).where(
                ProductionBudgetLedger.production_id == production_id,
                ProductionBudgetLedger.type == "reserve",
            )
        )).scalars().all()
        adjustment_count = (await session.execute(
            select(func.count(ProductionBudgetLedger.id)).where(
                ProductionBudgetLedger.production_id == production_id,
                ProductionBudgetLedger.type == "adjustment",
            )
        )).scalar_one()
        budget = await session.get(ProductionBudget, budget_id)

    assert resumes == [(320, "executing"), (320, "executing")]
    assert sorted(entry.amount for entry in reserve_entries) == [80, 240]
    assert adjustment_count == 1
    assert budget.reserved_credits == 320


@pytest.mark.asyncio
async def test_concurrent_generation_charges_preserve_budget_total(
    db_engine, as_system, monkeypatch,
):
    user_id = await _new_user(db_engine, as_system, credits=1000)
    project_id = new_id("proj")
    production_id = new_id("prod")
    budget_id = new_id("pbud")
    async with _factory(db_engine)() as session:
        await as_system(session)
        session.add(Project(
            id=project_id, user_id=user_id, title="Concurrent budget charge", status="generating",
            aspect_ratio="16:9", resolution="720p",
        ))
        await session.flush()
        session.add(Production(
            id=production_id, project_id=project_id, user_id=user_id, status="running",
            planning_status="approved", execution_status="running", production_type="movie",
        ))
        await session.flush()
        session.add(ProductionBudget(
            id=budget_id, production_id=production_id, project_id=project_id,
            user_id=user_id, estimated_credits=200, reserved_credits=200,
            consumed_credits=0, refunded_credits=0, status="executing",
        ))
        await session.commit()

    # Force both legacy unlocked reads to observe the same starting value.
    barrier = asyncio.Event()
    arrivals = 0
    original_get = ProductionBudgetService.get_for_production

    async def synchronized_get(service, selected_production_id):
        nonlocal arrivals
        row = await original_get(service, selected_production_id)
        arrivals += 1
        if arrivals == 2:
            barrier.set()
        await asyncio.wait_for(barrier.wait(), timeout=5)
        return row

    monkeypatch.setattr(ProductionBudgetService, "get_for_production", synchronized_get)

    async def record_charge(generation_id: str):
        async with _factory(db_engine)() as session:
            await as_system(session)
            await ProductionBudgetService(session).record_charge(
                production_id, generation_id=generation_id, amount=10,
            )
            await session.commit()

    await asyncio.gather(record_charge("generation_charge_a"), record_charge("generation_charge_b"))
    await asyncio.gather(
        record_charge("generation_charge_c"),
        record_charge("generation_charge_c"),
    )

    async with _factory(db_engine)() as session:
        await as_system(session)
        budget = await session.get(ProductionBudget, budget_id)
        charges = (await session.execute(
            select(ProductionBudgetLedger).where(
                ProductionBudgetLedger.production_id == production_id,
                ProductionBudgetLedger.type == "charge",
            )
        )).scalars().all()

    assert budget.consumed_credits == 30
    assert len(charges) == 3


@pytest.mark.asyncio
async def test_budget_charge_joins_callers_financial_transaction(db_engine, as_system):
    user_id = await _new_user(db_engine, as_system, credits=1000)
    project_id = new_id("proj")
    production_id = new_id("prod")
    budget_id = new_id("pbud")
    async with _factory(db_engine)() as session:
        await as_system(session)
        session.add(Project(
            id=project_id, user_id=user_id, title="Budget transaction", status="generating",
            aspect_ratio="16:9", resolution="720p",
        ))
        await session.flush()
        session.add(Production(
            id=production_id, project_id=project_id, user_id=user_id, status="running",
            planning_status="approved", execution_status="running", production_type="movie",
        ))
        await session.flush()
        session.add(ProductionBudget(
            id=budget_id, production_id=production_id, project_id=project_id,
            user_id=user_id, estimated_credits=200, reserved_credits=200,
            consumed_credits=0, refunded_credits=0, status="executing",
        ))
        await session.commit()

    async with _factory(db_engine)() as session:
        await as_system(session)
        await ProductionBudgetService(session).record_charge(
            production_id, generation_id="generation_rollback", amount=10,
        )
        await session.rollback()

    async with _factory(db_engine)() as session:
        await as_system(session)
        budget = await session.get(ProductionBudget, budget_id)
        charges = (await session.execute(
            select(ProductionBudgetLedger).where(
                ProductionBudgetLedger.production_id == production_id,
                ProductionBudgetLedger.type == "charge",
            )
        )).scalars().all()

    assert budget.consumed_credits == 0
    assert charges == []


@pytest.mark.asyncio
async def test_reusing_generation_key_with_changed_request_is_rejected(
    db_engine, as_system, monkeypatch,
):
    from app.core.exceptions import VividGenError

    user_id = await _new_user(db_engine, as_system, credits=100)
    key = f"generation:{new_id('attempt')}"

    async def fake_enqueue(_generation_id: str) -> None:
        return None

    monkeypatch.setattr(settings, "generation_provider", "fake")
    monkeypatch.setattr("app.jobs.queue.enqueue_generation_submission", fake_enqueue)

    async with _factory(db_engine)() as session:
        await as_system(session)
        await GenerationService(session).create(
            user_id=user_id,
            generation_type="text_to_image",
            model_id="flux-2",
            prompt="a lighthouse at dusk",
            idempotency_key=key,
        )

    async with _factory(db_engine)() as session:
        await as_system(session)
        with pytest.raises(VividGenError) as exc_info:
            await GenerationService(session).create(
                user_id=user_id,
                generation_type="text_to_image",
                model_id="flux-2",
                prompt="a lighthouse at noon",
                idempotency_key=key,
            )

    assert exc_info.value.http_status == 409
    assert exc_info.value.code == "IDEMPOTENCY_KEY_REUSED"


@pytest.mark.asyncio
async def test_uncertain_provider_outcome_creates_one_durable_review_case(
    db_engine, as_system, monkeypatch,
):
    user_id = await _new_user(db_engine, as_system, credits=100)
    key = f"generation:{new_id('attempt')}"

    async def fake_enqueue(_generation_id: str) -> None:
        return None

    monkeypatch.setattr(settings, "generation_provider", "fake")
    monkeypatch.setattr("app.jobs.queue.enqueue_generation_submission", fake_enqueue)
    async with _factory(db_engine)() as session:
        await as_system(session)
        generation = await GenerationService(session).create(
            user_id=user_id, generation_type="text_to_image", model_id="flux-2",
            prompt="a lighthouse at dusk", idempotency_key=key,
        )
        generation_id = generation.id

    for _ in range(2):
        async with _factory(db_engine)() as session:
            await as_system(session)
            await GenerationService(session)._mark_submission_outcome_unknown(
                generation_id, user_id, error_message="provider response timed out",
                production_id=None, production_task_id=None, provider="fal", model_id="flux-2",
                estimated_cost_usd=0.01, attempts_made=1, attempted_model_ids=["flux-2"],
                provider_request_id="fal-accepted-before-timeout",
            )

    async with _factory(db_engine)() as session:
        await as_system(session)
        cases = (await session.execute(
            select(AdminReviewCase).where(AdminReviewCase.generation_id == generation_id)
        )).scalars().all()
        events = (await session.execute(
            select(AdminReviewEvent).where(AdminReviewEvent.case_id == cases[0].id)
        )).scalars().all()
        generation_row = await session.get(Generation, generation_id)
        balance = (await session.execute(
            text('SELECT credits FROM auth."user" WHERE id = :uid'), {"uid": user_id},
        )).scalar_one()

    assert len(cases) == 1
    assert cases[0].status == "open"
    assert cases[0].reason == "provider_submission_outcome_unknown"
    assert [event.action for event in events].count("case_opened") == 1
    assert generation_row.status == "processing"
    assert generation_row.provider_request_id == "fal-accepted-before-timeout"
    assert cases[0].evidence_json["provider_request_id"] == "fal-accepted-before-timeout"
    assert generation_row.error_code == "PROVIDER_OUTCOME_UNKNOWN"
    assert balance == 100 - generation_row.credits_reserved


@pytest.mark.asyncio
async def test_concurrent_identical_generation_requests_reserve_once(
    db_engine, as_system, monkeypatch,
):
    user_id = await _new_user(db_engine, as_system, credits=100)
    key = f"generation:{new_id('attempt')}"
    enqueued: list[str] = []

    async def fake_enqueue(generation_id: str) -> None:
        enqueued.append(generation_id)

    monkeypatch.setattr(settings, "generation_provider", "fake")
    monkeypatch.setattr("app.jobs.queue.enqueue_generation_submission", fake_enqueue)

    async def create_once():
        async with _factory(db_engine)() as session:
            await as_system(session)
            return await GenerationService(session).create(
                user_id=user_id,
                generation_type="text_to_image",
                model_id="flux-2",
                prompt="a lighthouse at dusk",
                idempotency_key=key,
            )

    responses = await asyncio.gather(create_once(), create_once())
    async with _factory(db_engine)() as session:
        await as_system(session)
        count = (await session.execute(
            text("SELECT count(*) FROM core.generation WHERE user_id = :uid AND idempotency_key = :key"),
            {"uid": user_id, "key": key},
        )).scalar_one()
        reservations = (await session.execute(
            text("SELECT count(*) FROM core.credit_transaction WHERE generation_id = :gid AND type = 'GENERATION_RESERVATION'"),
            {"gid": responses[0].id},
        )).scalar_one()
        balance = (await session.execute(
            text('SELECT credits FROM auth."user" WHERE id = :uid'), {"uid": user_id},
        )).scalar_one()

    assert count == 1
    assert responses[0].id == responses[1].id
    assert reservations == 1
    assert enqueued == [responses[0].id]
    assert balance == 100 - responses[0].credits_reserved


@pytest.mark.asyncio
async def test_concurrent_distinct_requests_obey_user_generation_limit(
    db_engine, as_system, monkeypatch,
):
    from app.core.exceptions import ConcurrencyLimitExceededError

    user_id = await _new_user(db_engine, as_system, credits=1000)
    enqueued: list[str] = []

    async def fake_enqueue(generation_id: str) -> None:
        enqueued.append(generation_id)

    monkeypatch.setattr(settings, "generation_provider", "fake")
    monkeypatch.setattr(settings, "max_concurrent_generations_per_user", 1)
    monkeypatch.setattr("app.jobs.queue.enqueue_generation_submission", fake_enqueue)

    async def create_once(prompt: str):
        async with _factory(db_engine)() as session:
            await as_system(session)
            return await GenerationService(session).create(
                user_id=user_id,
                generation_type="text_to_image",
                model_id="flux-2",
                prompt=prompt,
                idempotency_key=f"generation:{new_id('attempt')}",
            )

    results = await asyncio.gather(
        create_once("a lighthouse at dusk"),
        create_once("a lighthouse at noon"),
        return_exceptions=True,
    )
    created = [result for result in results if not isinstance(result, Exception)]
    rejected = [result for result in results if isinstance(result, ConcurrencyLimitExceededError)]

    async with _factory(db_engine)() as session:
        await as_system(session)
        count = (await session.execute(
            text("SELECT count(*) FROM core.generation WHERE user_id = :uid AND status IN ('queued', 'reserving_credits', 'processing', 'postprocessing', 'cancellation_requested')"),
            {"uid": user_id},
        )).scalar_one()
        reservation_count = (await session.execute(
            text("SELECT count(*) FROM core.credit_transaction WHERE user_id = :uid AND type = 'GENERATION_RESERVATION'"),
            {"uid": user_id},
        )).scalar_one()

    assert len(created) == 1
    assert len(rejected) == 1
    assert count == 1
    assert reservation_count == 1
    assert len(enqueued) == 1
