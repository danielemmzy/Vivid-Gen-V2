"""Admin commit -> cancellation recovery using real isolated PostgreSQL/Redis/ARQ.

External Fal cancellation alone is contained. Requires the existing fail-closed
integration fixture; never run against an arbitrary local database.
"""
import asyncio
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from app.core.config import settings
from app.core.security import InternalPrincipal
from app.jobs import queue
from app.models.admin_review import AdminReviewCase
from app.models.credit import CreditTransaction
from app.models.generation import Generation
from app.routers.admin import (
    ResolveReviewRequest,
    observe_review_case_provider_status,
    resolve_review_case,
)
from app.scheduler.tasks import sweep_stuck_generations
from app.services.credits.service import CreditService
from app.workers.worker import WorkerSettings
from arq import create_pool
from arq.connections import RedisSettings
from arq.constants import job_key_prefix, result_key_prefix
from arq.worker import Worker
from fastapi import HTTPException
from sqlalchemy import func, select

from .test_admin_provider_observation_recovered import _factory, _seed_uncertain_case

pytestmark = pytest.mark.integration


@pytest.mark.parametrize("uncertain_provider_response", [False, True])
async def test_admin_cancellation_commit_survives_lost_admission(db_engine, as_system, monkeypatch, uncertain_provider_response):
    case_id, generation_id, request_id = await _seed_uncertain_case(db_engine, as_system)
    async with _factory(db_engine)() as session:
        await as_system(session)
        generation = await session.get(Generation, generation_id)
        user_id = generation.user_id
        generation.status = "cancellation_requested"
        generation.created_at = datetime(2000, 1, 1, tzinfo=UTC)
        generation.metadata_json = {
            **generation.metadata_json,
            "model_snapshot": {"provider": "fal", "provider_model_id": "fal-ai/flux-2"},
            "cancellation": {
                "status": "requested", "source": "user",
                "requested_at": (datetime.now(UTC) - timedelta(minutes=31)).isoformat(),
                "provider_contacted": False,
            },
        }
        session.add(CreditTransaction(
            id="reserve_" + uuid4().hex[:24], user_id=user_id, generation_id=generation_id,
            type="GENERATION_RESERVATION", amount=-10, balance_before=100, balance_after=90,
            description="Contained cancellation recovery reservation",
        ))
        await session.commit()

    monkeypatch.setattr(settings, "generation_provider", "fal")
    monkeypatch.setattr(settings, "fal_key", "contained-no-live-access")
    monkeypatch.setattr("app.routers.admin.fal_client.status", lambda *_a, **_kw: {"status": "IN_PROGRESS"})
    real_enqueue = queue.enqueue_provider_cancellation

    async def lost_admission(_id):
        raise TimeoutError("contained interruption before cancellation admission")

    monkeypatch.setattr(queue, "enqueue_provider_cancellation", lost_admission)
    principal = InternalPrincipal(user_id="admin_test", role="admin")
    async with _factory(db_engine)() as session:
        await as_system(session)
        await observe_review_case_provider_status(case_id, principal, session)
        with pytest.raises(HTTPException) as failure:
            await resolve_review_case(case_id, ResolveReviewRequest(
                decision="provider_accepted", reason="Contained accepted request recovery",
                provider_request_id=request_id,
            ), principal, session)
        assert failure.value.status_code == 503

    # The route error happened AFTER the durable admin decision.
    async with _factory(db_engine)() as session:
        await as_system(session)
        generation = await session.get(Generation, generation_id)
        case = await session.get(AdminReviewCase, case_id)
        assert case.status == "resolved"
        assert generation.status == "cancellation_requested"
        assert generation.provider_request_id == request_id
        assert generation.metadata_json["cancellation"]["provider_contacted"] is True

    queue_name = f"vg-test:cancel:{uuid4().hex}"
    job_id = f"cancel-generation:{generation_id}"
    pool = await create_pool(RedisSettings.from_dsn(settings.redis_url), default_queue_name=queue_name)
    provider_calls = []

    async def use_test_pool():
        return pool

    async def contained_cancel(_self, model_id, provider_request_id):
        provider_calls.append((model_id, provider_request_id))
        if uncertain_provider_response:
            raise TimeoutError("contained lost cancellation response after transport invocation")

    monkeypatch.setattr(queue, "get_queue", use_test_pool)
    monkeypatch.setattr(queue, "enqueue_provider_cancellation", real_enqueue)
    monkeypatch.setattr("app.jobs.cancellation.FalProvider.cancel", contained_cancel)
    try:
        # A fresh sweep re-discovers the persisted intent without reopening the
        # resolved case. Equivalent admission retains the same ARQ identity.
        await sweep_stuck_generations()
        assert job_id.encode() in await pool.zrange(queue_name, 0, -1)
        await real_enqueue(generation_id)
        assert (await pool.zrange(queue_name, 0, -1)).count(job_id.encode()) == 1
        worker = Worker(
            functions=WorkerSettings.functions,
            redis_settings=RedisSettings.from_dsn(settings.redis_url),
            queue_name=queue_name, burst=True, max_burst_jobs=1, handle_signals=False,
        )
        await asyncio.wait_for(worker.async_run(), timeout=20)
        assert provider_calls == [("fal-ai/flux-2", request_id)]
        async with _factory(db_engine)() as session:
            await as_system(session)
            generation = await session.get(Generation, generation_id)
            assert generation.status == "cancellation_requested"
            assert generation.metadata_json["cancellation"]["provider_cancel_status"] == ("unknown" if uncertain_provider_response else "accepted")
            assert generation.provider_request_id == request_id
            assert generation.credits_reserved == 10
            assert generation.credits_charged == 0
            assert await CreditService(session).balance(user_id) == 90
            assert (await session.execute(select(func.count()).select_from(CreditTransaction).where(
                CreditTransaction.generation_id == generation_id,
            ))).scalar_one() == 1
            assert (await session.execute(select(CreditTransaction.amount).where(
                CreditTransaction.generation_id == generation_id,
                CreditTransaction.type == "GENERATION_RESERVATION",
            ))).scalars().all() == [-10]
            assert (await session.get(AdminReviewCase, case_id)).status == ("open" if uncertain_provider_response else "resolved")
        await sweep_stuck_generations()
        assert job_id.encode() not in await pool.zrange(queue_name, 0, -1)
        if uncertain_provider_response:
            # Redis result retention is not a provider idempotency contract.
            # Remove ONLY this test's job result and replay the SAME logical
            # cancellation into a new registered worker after process restart.
            await pool.delete(f"{result_key_prefix}{job_id}")
            await real_enqueue(generation_id)
            restarted = Worker(functions=WorkerSettings.functions,
                redis_settings=RedisSettings.from_dsn(settings.redis_url),
                queue_name=queue_name, burst=True, max_burst_jobs=1, handle_signals=False)
            await asyncio.wait_for(restarted.async_run(), timeout=20)
        assert len(provider_calls) == 1
    finally:
        await pool.zrem(queue_name, job_id)
        await pool.delete(f"{job_key_prefix}{job_id}", f"{result_key_prefix}{job_id}")
        await pool.delete(queue_name, f"{queue_name}:health-check")
        await pool.aclose()
