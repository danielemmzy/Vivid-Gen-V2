"""Recover Director DAG progression after a generation's terminal commit."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.constants import ProductionTaskStatus, ProductionTaskType
from app.models.generation import Generation
from app.models.production import Production
from app.models.production_task import ProductionTask
from app.models.production_task_dependency import ProductionTaskDependency
from app.models.project import Project, Shot
from app.scheduler import tasks

from .conftest import new_id

pytestmark = pytest.mark.integration


def _factory(engine):
    return async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


async def _seed_pending_completion(
    engine, as_system, *, generation_status="completed", progression_outcome="completed",
    progression_status="pending",
):
    user_id = new_id("user")
    project_id = new_id("proj")
    production_id = new_id("prod")
    shot_id = new_id("shot")
    generation_id = new_id("gen")
    scene_task_id = new_id("task")
    voice_task_id = new_id("task")

    async with _factory(engine)() as session:
        await as_system(session)
        await session.execute(
            text('INSERT INTO auth."user" (id,name,email,"updatedAt",credits) '
                 'VALUES (:id,:name,:email,now(),100)'),
            {"id": user_id, "name": user_id, "email": f"{user_id}@test.local"},
        )
        project = Project(
            id=project_id, user_id=user_id, title="Completion recovery",
            status="generating", aspect_ratio="16:9", resolution="720p",
        )
        session.add(project)
        await session.flush()
        production = Production(
            id=production_id, project_id=project_id, user_id=user_id,
            status="running", execution_status="running", production_type="movie",
        )
        session.add(production)
        await session.flush()
        project.current_production_id = production_id
        shot = Shot(
            id=shot_id, project_id=project_id, production_id=production_id,
            order_index=0, status="queued", prompt="A lighthouse at dusk",
            duration_seconds=5, model_id="wan-2.2-ti2v-5b",
        )
        session.add(shot)
        await session.flush()
        session.add_all([
            ProductionTask(
                id=scene_task_id, production_id=production_id, project_id=project_id,
                user_id=user_id, type=ProductionTaskType.SCENE, scene_number=1,
                status=ProductionTaskStatus.RUNNING, shot_id=shot_id,
            ),
            ProductionTask(
                id=voice_task_id, production_id=production_id, project_id=project_id,
                user_id=user_id, type=ProductionTaskType.VOICE, status=ProductionTaskStatus.BLOCKED,
            ),
        ])
        session.add(ProductionTaskDependency(
            id=new_id("dep"), production_id=production_id, user_id=user_id,
            upstream_task_id=scene_task_id, downstream_task_id=voice_task_id,
        ))
        session.add(Generation(
            id=generation_id, user_id=user_id, type="text_to_video", status=generation_status,
            model_id="wan-2.2-ti2v-5b", project_id=project_id,
            production_id=production_id, shot_id=shot_id, credits_reserved=10,
            credits_charged=10, metadata_json=(
                {"production_progression": {
                    "status": progression_status, "outcome": progression_outcome,
                }} if progression_status is not None else {}
            ),
        ))
        shot.generation_id = generation_id
        await session.commit()
    return user_id, project_id, production_id, shot_id, generation_id, scene_task_id, voice_task_id


@pytest.mark.asyncio
async def test_completed_generation_recovery_advances_scene_and_downstream_once(
    db_engine, as_system, monkeypatch,
):
    seeded = await _seed_pending_completion(db_engine, as_system)
    user_id, project_id, production_id, shot_id, generation_id, scene_task_id, voice_task_id = seeded
    enqueued: list[tuple[str, str, str]] = []

    @asynccontextmanager
    async def system_session():
        async with _factory(db_engine)() as session:
            await as_system(session)
            yield session

    async def enqueue(job_name: str, task_id: str, *, dispatch_id: str) -> None:
        enqueued.append((job_name, task_id, dispatch_id))

    monkeypatch.setattr(tasks, "system_session", system_session)
    monkeypatch.setattr("app.jobs.queue.enqueue_production_task", enqueue)

    first, second = await asyncio.gather(
        tasks.recover_completed_generation_progressions(),
        tasks.recover_completed_generation_progressions(),
    )
    third = await tasks.recover_completed_generation_progressions()

    async with _factory(db_engine)() as session:
        await as_system(session)
        generation = await session.get(Generation, generation_id)
        shot = await session.get(Shot, shot_id)
        scene = await session.get(ProductionTask, scene_task_id)
        voice = await session.get(ProductionTask, voice_task_id)

    assert first + second >= 1
    assert third == 0
    assert generation.metadata_json["production_progression"]["status"] == "completed"
    assert shot.status == "completed"
    assert scene.status == "completed"
    assert voice.status == "queued"
    dispatches = [entry for entry in enqueued if entry[:2] == ("run_voice_task", voice_task_id)]
    assert dispatches
    assert len({entry[2] for entry in dispatches}) == 1
    assert generation.project_id == project_id
    assert generation.production_id == production_id


@pytest.mark.asyncio
async def test_refunded_generation_recovery_fails_scene_without_unblocking_work(
    db_engine, as_system, monkeypatch,
):
    seeded = await _seed_pending_completion(
        db_engine, as_system,
        generation_status="refunded", progression_outcome="failed",
        progression_status=None,
    )
    _user_id, _project_id, _production_id, shot_id, generation_id, scene_task_id, voice_task_id = seeded
    enqueued: list[tuple[str, str]] = []

    @asynccontextmanager
    async def system_session():
        async with _factory(db_engine)() as session:
            await as_system(session)
            yield session

    async def enqueue(job_name: str, task_id: str, *, dispatch_id: str) -> None:
        enqueued.append((job_name, task_id))

    monkeypatch.setattr(tasks, "system_session", system_session)
    monkeypatch.setattr("app.jobs.queue.enqueue_production_task", enqueue)

    await tasks.recover_completed_generation_progressions()

    async with _factory(db_engine)() as session:
        await as_system(session)
        generation = await session.get(Generation, generation_id)
        shot = await session.get(Shot, shot_id)
        scene = await session.get(ProductionTask, scene_task_id)
        voice = await session.get(ProductionTask, voice_task_id)

    assert generation.metadata_json["production_progression"]["status"] == "completed"
    assert shot.status == "failed"
    assert scene.status == "failed"
    assert voice.status == "failed"
    assert enqueued == []
