"""PostgreSQL + Redis + registered-worker proof for durable DAG admission."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timezone
from uuid import uuid4

import pytest
from arq import create_pool
from arq.connections import RedisSettings
from arq.constants import job_key_prefix, result_key_prefix
from arq.worker import Worker
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import settings
from app.core.constants import ProductionTaskStatus, ProductionTaskType
from app.jobs import queue
from app.models.production import Production
from app.models.production_plan import ProductionPlanRecord
from app.models.production_task import ProductionTask
from app.models.production_task_dependency import ProductionTaskDependency
from app.models.project import Project
from app.orchestration import scheduler
from app.workers.worker import WorkerSettings

from .conftest import new_id

pytestmark = pytest.mark.integration


@pytest.mark.asyncio
@pytest.mark.parametrize("interrupt_before_propagation", [False, True])
async def test_lost_queue_ack_replays_one_registered_worker_execution(
    db_engine, as_system, monkeypatch, interrupt_before_propagation
):
    """An accepted-but-unacknowledged job keeps its dispatch ID through replay."""
    user_id = new_id("user")
    project_id = new_id("proj")
    production_id = new_id("prod")
    task_id = new_id("task")
    render_task_id = new_id("task")
    queue_name = f"vg-test:{uuid4().hex}"
    dispatches: list[tuple[str, str, str]] = []
    factory = async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)

    async with factory() as session:
        await as_system(session)
        project = Project(
            id=project_id,
            user_id=user_id,
            title="Dispatch recovery test",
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
        session.add_all(
            [
                ProductionPlanRecord(
                    id=new_id("pplan"),
                    production_id=production_id,
                    project_id=project_id,
                    user_id=user_id,
                    version=1,
                    status="approved",
                    plan_json={
                        "project_type": "video",
                        "title": "Dispatch recovery test",
                        "duration_seconds": 5,
                        "scenes": [
                            {
                                "scene_number": 1,
                                "duration_seconds": 5,
                                "purpose": "test",
                                "visual_prompt": "synthetic test scene",
                            }
                        ],
                    },
                ),
                ProductionTask(
                    id=task_id,
                    production_id=production_id,
                    project_id=project_id,
                    user_id=user_id,
                    type=ProductionTaskType.VOICE,
                    status=ProductionTaskStatus.READY,
                ),
                ProductionTask(
                    id=render_task_id,
                    production_id=production_id,
                    project_id=project_id,
                    user_id=user_id,
                    type=ProductionTaskType.CAPTIONS if interrupt_before_propagation else ProductionTaskType.RENDER,
                    status=ProductionTaskStatus.BLOCKED,
                ),
                ProductionTaskDependency(
                    id=new_id("dep"),
                    production_id=production_id,
                    user_id=user_id,
                    upstream_task_id=task_id,
                    downstream_task_id=render_task_id,
                ),
            ]
        )
        await session.commit()

    pool = await create_pool(
        RedisSettings.from_dsn(settings.redis_url), default_queue_name=queue_name
    )

    async def use_test_pool():
        return pool

    monkeypatch.setattr(queue, "get_queue", use_test_pool)
    real_enqueue = queue.enqueue_production_task
    first_ack_lost = True

    async def accept_then_lose_ack(job_name: str, current_task_id: str, *, dispatch_id: str):
        nonlocal first_ack_lost
        dispatches.append((job_name, current_task_id, dispatch_id))
        await real_enqueue(job_name, current_task_id, dispatch_id=dispatch_id)
        if first_ack_lost:
            first_ack_lost = False
            raise TimeoutError("simulated lost Redis acknowledgement")

    monkeypatch.setattr(queue, "enqueue_production_task", accept_then_lose_ack)
    real_propagate = scheduler.on_task_completed
    interrupted = False

    async def interrupt_after_terminal_commit(session, current_task_id, **kwargs):
        nonlocal interrupted
        if interrupt_before_propagation and current_task_id == task_id and not interrupted:
            interrupted = True
            raise RuntimeError("contained interruption after terminal parent commit")
        await real_propagate(session, current_task_id, **kwargs)

    monkeypatch.setattr(scheduler, "on_task_completed", interrupt_after_terminal_commit)
    try:
        async with factory() as session:
            await as_system(session)
            task = await session.get(ProductionTask, task_id)
            with pytest.raises(TimeoutError, match="lost Redis acknowledgement"):
                await scheduler.enqueue_task(session, task)
            assert task.status == ProductionTaskStatus.DISPATCHING

        # Age only this test row past the bounded recovery quiet period, then
        # exercise the real scheduler sweep. The saved dispatch ID makes ARQ
        # suppress the duplicate queue item.
        async with factory() as session:
            await as_system(session)
            task = await session.get(ProductionTask, task_id)
            # Make this row the first eligible READY/dispatch candidate in a
            # persistent integration database that may contain older fixtures.
            task.updated_at = datetime(2000, 1, 1, tzinfo=timezone.utc)
            await session.commit()

        assert await scheduler.recover_pending_production_task_dispatches(batch_size=1) == 1
        async with factory() as session:
            await as_system(session)
            task = await session.get(ProductionTask, task_id)
            assert task.status == ProductionTaskStatus.QUEUED

        voice_dispatches = [item for item in dispatches if item[1] == task_id]
        assert len(voice_dispatches) == 2
        assert voice_dispatches[0][2] == voice_dispatches[1][2]

        # Use the actual registered production handlers against the isolated
        # queue. The disabled voiceover setting cannot call a provider or S3.
        worker = Worker(
            functions=WorkerSettings.functions,
            redis_settings=RedisSettings.from_dsn(settings.redis_url),
            queue_name=queue_name,
            burst=True,
            max_burst_jobs=1,
            handle_signals=False,
        )
        await asyncio.wait_for(worker.async_run(), timeout=20)

        if interrupt_before_propagation:
            async with factory() as session:
                await as_system(session)
                task = await session.get(ProductionTask, task_id)
                child = await session.get(ProductionTask, render_task_id)
                assert task.status == ProductionTaskStatus.SKIPPED
                assert task.output_json == {"segments": []}
                assert child.status == ProductionTaskStatus.BLOCKED
                task.updated_at = datetime(2000, 1, 1, tzinfo=UTC)
                await session.commit()
            assert await scheduler.recover_pending_production_task_dispatches(batch_size=1) == 1

        async with factory() as session:
            await as_system(session)
            task = await session.get(ProductionTask, task_id)
            render_task = await session.get(ProductionTask, render_task_id)
            production = await session.get(Production, production_id)
            assert task.status == ProductionTaskStatus.SKIPPED
            assert task.output_json == {"segments": [], "_task_progression": "complete"}
            assert "_queue_dispatch" not in (task.output_json or {})
            assert render_task.status == ProductionTaskStatus.QUEUED
            assert production.status == "running"

        if interrupt_before_propagation:
            child_worker = Worker(
                functions=WorkerSettings.functions,
                redis_settings=RedisSettings.from_dsn(settings.redis_url),
                queue_name=queue_name, burst=True, max_burst_jobs=1, handle_signals=False,
            )
            await asyncio.wait_for(child_worker.async_run(), timeout=20)
            async with factory() as session:
                await as_system(session)
                parent = await session.get(ProductionTask, task_id)
                child = await session.get(ProductionTask, render_task_id)
                assert parent.status == ProductionTaskStatus.SKIPPED
                assert child.status == ProductionTaskStatus.SKIPPED
                assert parent.output_json == {"segments": [], "_task_progression": "complete"}
            assert len([item for item in dispatches if item[1] == render_task_id]) == 1

    finally:
        # Remove only this test's unique queue, job, result and dispatch keys.
        job_ids = [
            f"production-task:{current_task_id}:{dispatch_id}"
            for _job_name, current_task_id, dispatch_id in set(dispatches)
        ]
        try:
            async with factory() as session:
                await as_system(session)
                project = await session.get(Project, project_id)
                if project is not None:
                    await session.delete(project)
                    await session.commit()
            if job_ids:
                await pool.zrem(queue_name, *job_ids)
                await pool.delete(
                    *[f"{job_key_prefix}{job_id}" for job_id in job_ids],
                    *[f"{result_key_prefix}{job_id}" for job_id in job_ids],
                )
            await pool.delete(queue_name)
            await pool.delete(f"{queue_name}:health-check")
        finally:
            await pool.aclose()
