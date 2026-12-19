"""Phase 2 rendering against real PostgreSQL (snapshots, promotion, preview).

Every test runs inside a transaction that is rolled back. FFmpeg is never
invoked: `render_manifest_to_file` is replaced with a stub that returns the
manifest's immutable output key. That keeps these tests fast and deterministic
while still exercising the real builder, snapshot, promotion, and job paths.
"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import settings as app_settings
from app.core.exceptions import EditorRenderBlocked
from app.jobs import cleanup as cleanup_jobs
from app.jobs import preview as preview_jobs
from app.jobs import production as production_jobs
from app.models.asset import Asset
from app.models.credit import CreditTransaction
from app.models.generation import Generation
from app.models.production import Production
from app.models.production_plan import ProductionPlanRecord
from app.models.production_task import ProductionTask
from app.models.project import Project, Shot
from app.models.render_job import RenderJob
from app.models.stored_file import StoredFile
from app.orchestration import render_manifest_builder as builder
from app.orchestration.production_plan import ProductionPlan, ScenePlan
from app.services.media.ffmpeg import FfmpegError
from app.core.exceptions import StorageUnavailableError
from botocore.exceptions import EndpointConnectionError

pytestmark = pytest.mark.integration

USER_ID = "user_editor_phase2"


@pytest_asyncio.fixture(scope="module")
async def db_engine():
    engine = create_async_engine(
        app_settings.database_url,
        poolclass=NullPool,
        connect_args={
            "server_settings": {"app.is_system_context": "true", "app.current_user_id": ""}
        },
    )
    try:
        async with engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
    except Exception as exc:  # noqa: BLE001
        await engine.dispose()
        pytest.skip(f"PostgreSQL is not reachable: {exc}")
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def db_session(db_engine):
    async with db_engine.connect() as connection:
        outer = await connection.begin()
        session = AsyncSession(
            bind=connection,
            expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        )
        try:
            yield session
        finally:
            await session.close()
            if outer.is_active:
                await outer.rollback()


def _patch_session(monkeypatch, module, session: AsyncSession) -> None:
    @asynccontextmanager
    async def _system_session():
        yield session

    monkeypatch.setattr(module, "system_session", _system_session)


def _timeline(*, revision: int = 3, captions: bool = True) -> dict:
    return {
        "version": 2,
        "revision": revision,
        "clips": [
            {
                "id": "clip_1",
                "shotId": "shot_p2_1",
                "duration": 5,
                "trimStart": 0,
                "trimEnd": 0,
                "transition": "fade",
                "transitionDuration": 0.3,
                "volume": 100,
                "muted": False,
            },
            {
                "id": "clip_2",
                "shotId": "shot_p2_2",
                "duration": 5,
                "trimStart": 0,
                "trimEnd": 0,
                "transition": "none",
                "transitionDuration": 0.3,
                "volume": 100,
                "muted": False,
            },
        ],
        "textLayers": [
            {"id": "text_1", "text": "Hello", "start": 1, "duration": 2, "style": "title", "size": "lg"}
        ],
        "audioLayers": [
            {
                "id": "audio_1",
                "assetId": "asset_p2_music",
                "source": "upload",
                "start": 0,
                "duration": 10,
                "volume": 50,
                "kind": "music",
                "loop": False,
                "fadeIn": 0,
                "fadeOut": 0,
                "muted": False,
            }
        ],
        "assetLayers": [
            {
                "id": "asset_layer_1",
                "assetId": "asset_p2_image",
                "start": 1,
                "duration": 2,
                "position": "top_right",
                "size": "sm",
                "opacity": 0.8,
            }
        ],
        "captions": {"enabled": captions},
        "aspectRatio": "16:9",
        "zoom": 1,
        "selectedId": None,
    }


async def _model_id(session: AsyncSession) -> str:
    value = (await session.execute(text("SELECT id FROM core.ai_model LIMIT 1"))).scalar_one_or_none()
    if value is None:
        pytest.skip("No AI model row is seeded in this database")
    return value


async def _seed(
    session: AsyncSession,
    *,
    suffix: str = "p2_test",
    timeline: dict | None = None,
    project_status: str = "ready",
    output_s3_key: str | None = None,
    rendered_render_job_id: str | None = None,
    rendered_revision: int | None = None,
) -> tuple[Project, Production, list[Shot], ProductionTask]:
    legacy_ids = {
        "proj": "proj_p2_test",
        "prod": "prod_p2_test",
        "ppr": "ppr_p2_test",
        "asset_music": "asset_p2_music",
        "asset_image": "asset_p2_image",
        "task_captions": "task_p2_captions",
        "task_music": "task_p2_music",
        "task_render": "task_p2_render",
    }

    def entity_id(prefix: str) -> str:
        if suffix == "p2_test":
            if prefix in legacy_ids:
                return legacy_ids[prefix]
            index = prefix.removeprefix("gen").removeprefix("shot").removeprefix("task_scene")
            if prefix.startswith("gen"):
                return f"gen_p2_{index}"
            if prefix.startswith("shot"):
                return f"shot_p2_{index}"
            if prefix.startswith("task_scene"):
                return f"task_p2_scene_{index}"
        return f"{prefix}_{suffix}"
    model_id = await _model_id(session)
    project = Project(
        id=entity_id("proj"),
        user_id=USER_ID,
        title="Phase 2 render",
        status=project_status,
        output_s3_key=output_s3_key,
        rendered_render_job_id=rendered_render_job_id,
        rendered_revision=rendered_revision,
        metadata_json={"editor_timeline": timeline if timeline is not None else _timeline()},
    )
    session.add(project)
    await session.flush()

    production = Production(
        id=entity_id("prod"),
        project_id=project.id,
        user_id=USER_ID,
        status="completed",
        planning_status="completed",
        execution_status="completed",
    )
    session.add(production)
    project.current_production_id = production.id
    await session.flush()

    session.add(
        ProductionPlanRecord(
            id=entity_id("ppr"),
            production_id=production.id,
            project_id=project.id,
            user_id=USER_ID,
            version=1,
            status="approved",
            plan_json=ProductionPlan(
                project_type="video",
                title="Phase 2",
                duration_seconds=10,
                scenes=[
                    ScenePlan(scene_number=1, duration_seconds=5, purpose="hook", visual_prompt="one"),
                    ScenePlan(scene_number=2, duration_seconds=5, purpose="body", visual_prompt="two"),
                ],
            ).model_dump(mode="json"),
            approved_at=datetime.now(UTC),
        )
    )

    shots: list[Shot] = []
    for index in (1, 2):
        generation_id = entity_id(f"gen{index}")
        session.add(
            Generation(
                id=generation_id,
                user_id=USER_ID,
                type="text_to_video",
                status="completed",
                model_id=model_id,
                output_s3_key=f"generations/{USER_ID}/{generation_id}.mp4",
                duration_seconds=5,
            )
        )
        shot = Shot(
            id=entity_id(f"shot{index}"),
            project_id=project.id,
            order_index=index,
            status="completed",
            prompt=f"scene {index}",
            duration_seconds=5,
            character_ids=[],
            generation_id=generation_id,
            generation_history=[],
        )
        session.add(shot)
        shots.append(shot)
        # Flush the generation + shot before referencing them from a task: the
        # columns are plain FKs without ORM relationships, so SQLAlchemy cannot
        # order these inserts itself.
        await session.flush()
        session.add(
            ProductionTask(
                id=entity_id(f"task_scene{index}"),
                production_id=production.id,
                project_id=project.id,
                user_id=USER_ID,
                type="scene",
                scene_number=index,
                shot_id=shot.id,
                status="completed",
                output_json={"generation_id": generation_id},
            )
        )

    session.add_all([
        Asset(
            id=entity_id("asset_music"), project_id=project.id, user_id=USER_ID, type="audio",
            source="upload", s3_key=f"uploads/{USER_ID}/music.mp3", mime_type="audio/mpeg",
        ),
        Asset(
            id=entity_id("asset_image"), project_id=project.id, user_id=USER_ID, type="image",
            source="upload", s3_key=f"uploads/{USER_ID}/badge.png", mime_type="image/png",
        ),
    ])
    session.add_all([
        ProductionTask(
            id=entity_id("task_captions"), production_id=production.id, project_id=project.id,
            user_id=USER_ID, type="captions", status="completed",
            output_json={"asset_id": entity_id("asset_captions"), "s3_key": f"generations/{USER_ID}/captions.srt"},
        ),
        ProductionTask(
            id=entity_id("task_music"), production_id=production.id, project_id=project.id,
            user_id=USER_ID, type="music", status="completed",
            output_json={"tracks": [{
                "asset_id": "dag_music", "s3_key": f"generations/{USER_ID}/dag_music.mp3",
                "role": "music", "start_seconds": 0, "duration_seconds": 10, "volume": 0.2,
            }]},
        ),
        ProductionTask(
            id=entity_id("task_render"), production_id=production.id, project_id=project.id,
            user_id=USER_ID, type="render", status="running",
            started_at=datetime.now(UTC),
        ),
    ])
    await session.flush()
    render_task = await session.get(ProductionTask, entity_id("task_render"))
    return project, production, shots, render_task


def _patch_render(monkeypatch, module) -> None:
    async def _render(manifest):
        return manifest.output_s3_key

    monkeypatch.setattr(module, "render_manifest_to_file", _render)


def _patch_scheduler(monkeypatch, module) -> None:
    async def _noop(*args, **kwargs):
        return None

    monkeypatch.setattr(module.scheduler, "on_task_completed", _noop)


def _patch_budget(monkeypatch) -> None:
    async def _noop(self, production_id):
        return None

    from app.services.production import budget_service

    monkeypatch.setattr(
        budget_service.ProductionBudgetService, "reconcile_on_completion", _noop
    )
    monkeypatch.setattr(
        budget_service.ProductionBudgetService, "reconcile_on_failure", _noop
    )


async def test_builder_applies_fades_layers_and_editor_audio(db_session):
    project, production, _shots, _render_task = await _seed(db_session)
    plan = ProductionPlan.model_validate(
        (
            await db_session.execute(
                select(ProductionPlanRecord).where(
                    ProductionPlanRecord.production_id == production.id
                )
            )
        ).scalar_one().plan_json
    )

    manifest = await builder.assemble_manifest_from_tasks(
        db_session, production, plan, render_purpose="master", render_job_id="rjob_p2_builder"
    )

    assert [track.scene_number for track in manifest.video_tracks] == [1, 2]
    assert manifest.video_tracks[0].transition == "fade"
    assert manifest.video_tracks[0].transition_duration_seconds == 0.3
    assert manifest.target_duration_seconds == pytest.approx(9.7, abs=0.001)
    assert manifest.truncated is False
    assert manifest.output_s3_key.endswith(
        f"/projects/{project.id}/renders/rjob_p2_builder/master.mp4"
    )
    # The DAG music task exists but the non-muted timeline layer wins.
    assert [track.s3_key for track in manifest.audio_tracks] == [
        f"uploads/{USER_ID}/music.mp3"
    ]
    assert manifest.audio_tracks[0].role == "music"
    assert manifest.audio_tracks[0].volume == pytest.approx(0.5)
    # Captions enabled, project asset layer scaled/timed, text layer sized.
    assert manifest.caption_track is not None
    image_layers = [overlay for overlay in manifest.overlays if overlay.asset_id == "asset_p2_image"]
    assert len(image_layers) == 1
    layer = image_layers[0]
    assert (layer.start_seconds, layer.duration_seconds, layer.scale, layer.z_index) == (1, 2, "sm", 20)
    assert layer.position == "top_right"
    assert manifest.text_overlays[0].size == "lg"
    assert manifest.text_overlays[0].position == "center"


async def test_builder_honours_captions_toggle(db_session):
    _project, production, _shots, _render_task = await _seed(
        db_session, timeline=_timeline(captions=False)
    )
    plan = ProductionPlan.model_validate(
        (
            await db_session.execute(
                select(ProductionPlanRecord).where(
                    ProductionPlanRecord.production_id == production.id
                )
            )
        ).scalar_one().plan_json
    )

    manifest = await builder.assemble_manifest_from_tasks(
        db_session, production, plan, render_purpose="master", render_job_id="rjob_p2_caps"
    )

    assert manifest.caption_track is None


async def test_builder_strict_readiness_names_blocked_shots(db_session):
    timeline = _timeline()
    timeline["clips"][1]["shotId"] = "shot_p2_missing"
    _project, production, _shots, _render_task = await _seed(db_session, timeline=timeline)
    plan = ProductionPlan.model_validate(
        (
            await db_session.execute(
                select(ProductionPlanRecord).where(
                    ProductionPlanRecord.production_id == production.id
                )
            )
        ).scalar_one().plan_json
    )

    with pytest.raises(EditorRenderBlocked) as blocked:
        await builder.assemble_manifest_from_tasks(
            db_session, production, plan, render_purpose="master", render_job_id="rjob_p2_blocked"
        )
    assert blocked.value.details["reason"] == "locked_clips"
    assert blocked.value.details["blocked_shots"][0]["shotId"] == "shot_p2_missing"


async def test_preview_manifest_is_capped_420p_and_truncated(db_session):
    timeline = _timeline()
    for clip in timeline["clips"]:
        clip["duration"] = 80
        clip["transition"] = "none"
    project, production, _shots, _render_task = await _seed(db_session, timeline=timeline)
    plan = ProductionPlan.model_validate(
        (
            await db_session.execute(
                select(ProductionPlanRecord).where(
                    ProductionPlanRecord.production_id == production.id
                )
            )
        ).scalar_one().plan_json
    )

    manifest = await builder.assemble_manifest_from_tasks(
        db_session,
        production,
        plan,
        render_purpose="preview",
        render_job_id="rjob_p2_preview",
        preview_max_seconds=120,
    )

    assert manifest.truncated is True
    assert manifest.target_duration_seconds == pytest.approx(120)
    assert manifest.output_height == 420
    assert manifest.output_s3_key == (
        f"previews/{USER_ID}/projects/{project.id}/preview_r3_rjob_p2_preview.mp4"
    )


async def test_run_render_task_promotes_new_master_and_snapshots(db_session, monkeypatch):
    project, production, shots, _render_task = await _seed(db_session)
    _patch_session(monkeypatch, production_jobs, db_session)
    _patch_render(monkeypatch, production_jobs)
    _patch_scheduler(monkeypatch, production_jobs)
    _patch_budget(monkeypatch)

    await production_jobs.run_render_task(None, "task_p2_render")

    job = (
        await db_session.execute(
            select(RenderJob).where(RenderJob.project_id == project.id)
        )
    ).scalar_one()
    assert job.render_purpose == "master"
    assert job.status == "completed"
    assert job.timeline_revision == 3
    assert job.shot_versions_json == {shot.id: shot.generation_id for shot in shots}
    assert job.catalog_version == builder.editor_snapshot.asset_catalog_version()
    assert job.output_s3_key.endswith(f"/renders/{job.id}/master.mp4")
    assert float(job.duration_seconds) == pytest.approx(9.7, abs=0.001)

    refreshed = await db_session.get(Project, project.id)
    assert refreshed.output_s3_key == job.output_s3_key
    assert refreshed.rendered_render_job_id == job.id
    assert refreshed.rendered_revision == 3
    assert refreshed.status == "ready"
    assert refreshed.error_message is None

    refreshed_task = await db_session.get(ProductionTask, "task_p2_render")
    assert refreshed_task.status == "completed"
    refreshed_production = await db_session.get(Production, production.id)
    assert refreshed_production.status == "completed"


async def test_failed_render_keeps_previous_master_and_status(db_session, monkeypatch):
    session = db_session
    previous_master = "generations/old/master.mp4"
    project, _production, _shots, _render_task = await _seed(
        session,
        project_status="ready",
        output_s3_key=previous_master,
        rendered_revision=2,
    )
    old_job = RenderJob(
        id="rjob_p2_old",
        project_id=project.id,
        user_id=USER_ID,
        status="completed",
        render_purpose="master",
        started_at=datetime.now(UTC) - timedelta(hours=1),
    )
    session.add(old_job)
    await session.flush()
    project.rendered_render_job_id = old_job.id
    await session.flush()
    _patch_session(monkeypatch, production_jobs, session)
    _patch_scheduler(monkeypatch, production_jobs)
    _patch_budget(monkeypatch)

    async def _boom(manifest):
        raise FfmpegError("ffmpeg exploded")

    monkeypatch.setattr(production_jobs, "render_manifest_to_file", _boom)

    await production_jobs.run_render_task(None, "task_p2_render")

    refreshed = await session.get(Project, project.id)
    assert refreshed.output_s3_key == previous_master
    assert refreshed.rendered_render_job_id == old_job.id
    assert refreshed.rendered_revision == 2
    assert refreshed.status == "ready"
    failed = (
        await session.execute(select(RenderJob).where(RenderJob.project_id == project.id))
    ).scalars().all()
    new_job = next(job for job in failed if job.id != old_job.id)
    assert new_job.status == "failed"
    assert "ffmpeg exploded" in (new_job.error or "")


async def test_failed_rerender_real_scheduler_keeps_ready_and_previous_master(
    db_session, monkeypatch
):
    """Real `on_task_completed`: only the render failed, so the project stays
    `ready` with its previous master despite the production now being failed."""
    session = db_session
    previous_master = "generations/old/master.mp4"
    project, production, _shots, _render_task = await _seed(
        session, output_s3_key=previous_master, rendered_revision=2
    )
    old_job = RenderJob(
        id="rjob_p2_old", project_id=project.id, user_id=USER_ID,
        status="completed", render_purpose="master",
        started_at=datetime.now(UTC) - timedelta(hours=1),
    )
    session.add(old_job)
    await session.flush()
    project.rendered_render_job_id = old_job.id
    # render-editor does this before enqueueing the render task.
    project.status = "assembling"
    production.status = "running"
    production.execution_status = "running"
    await session.flush()

    _patch_session(monkeypatch, production_jobs, session)
    _patch_budget(monkeypatch)

    async def _boom(manifest):
        raise FfmpegError("ffmpeg exploded")

    monkeypatch.setattr(production_jobs, "render_manifest_to_file", _boom)

    await production_jobs.run_render_task(None, "task_p2_render")

    refreshed = await session.get(Project, project.id)
    assert refreshed.status == "ready"
    assert refreshed.output_s3_key == previous_master
    assert refreshed.rendered_render_job_id == old_job.id
    assert refreshed.rendered_revision == 2

    refreshed_production = await session.get(Production, production.id)
    assert refreshed_production.status == "failed"


async def test_failed_first_render_real_scheduler_fails_project(db_session, monkeypatch):
    """With no previous master there is nothing playable, so the project fails."""
    session = db_session
    project, production, _shots, _render_task = await _seed(session)
    project.status = "assembling"
    production.status = "running"
    production.execution_status = "running"
    await session.flush()

    _patch_session(monkeypatch, production_jobs, session)
    _patch_budget(monkeypatch)

    async def _boom(manifest):
        raise FfmpegError("ffmpeg exploded")

    monkeypatch.setattr(production_jobs, "render_manifest_to_file", _boom)

    await production_jobs.run_render_task(None, "task_p2_render")

    refreshed = await session.get(Project, project.id)
    assert refreshed.status == "failed"
    assert refreshed.output_s3_key is None
    assert "ffmpeg exploded" in (refreshed.error_message or "")


async def test_preview_job_never_touches_project_master_or_credits(db_session, monkeypatch):
    project, production, _shots, _render_task = await _seed(
        db_session, project_status="ready", output_s3_key="generations/old/master.mp4"
    )
    preview_job = RenderJob(
        id="rjob_p2_preview_run",
        project_id=project.id,
        production_id=production.id,
        user_id=USER_ID,
        status="queued",
        render_purpose="preview",
    )
    db_session.add(preview_job)
    await db_session.flush()

    _patch_session(monkeypatch, preview_jobs, db_session)
    _patch_render(monkeypatch, preview_jobs)
    monkeypatch.setattr(preview_jobs, "object_exists", lambda _key: True)
    before_credits = (
        await db_session.execute(select(CreditTransaction))
    ).scalars().all()

    await preview_jobs.run_preview_render(None, preview_job.id)

    refreshed_job = await db_session.get(RenderJob, preview_job.id)
    assert refreshed_job.status == "completed"
    assert refreshed_job.output_s3_key.startswith(f"previews/{USER_ID}/projects/{project.id}/")
    assert float(refreshed_job.duration_seconds) == pytest.approx(9.7, abs=0.001)
    assert refreshed_job.manifest_json["truncated"] is False

    refreshed_project = await db_session.get(Project, project.id)
    assert refreshed_project.output_s3_key == "generations/old/master.mp4"
    assert refreshed_project.status == "ready"
    assert refreshed_project.rendered_render_job_id is None
    after_credits = (await db_session.execute(select(CreditTransaction))).scalars().all()
    assert len(after_credits) == len(before_credits)
    master_assets = (
        await db_session.execute(
            select(Asset).where(
                Asset.project_id == project.id,
                Asset.type == "video",
                Asset.source == "render",
            )
        )
    ).scalars().all()
    assert master_assets == []


async def test_preview_worker_rejects_timeline_superseded_after_enqueue(db_session, monkeypatch):
    project, production, shots, _render_task = await _seed(db_session)
    preview_job = RenderJob(
        id="rjob_p2_preview_superseded",
        project_id=project.id,
        production_id=production.id,
        user_id=USER_ID,
        status="queued",
        render_purpose="preview",
        timeline_revision=3,
        shot_versions_json={shot.id: shot.generation_id for shot in shots},
    )
    db_session.add(preview_job)
    await db_session.flush()

    # This is the timeline save that wins after enqueue but before dequeue.
    project.metadata_json = {"editor_timeline": _timeline(revision=4)}
    await db_session.flush()
    _patch_session(monkeypatch, preview_jobs, db_session)

    async def _must_not_render(_manifest):
        pytest.fail("a superseded preview must be rejected before FFmpeg")

    monkeypatch.setattr(preview_jobs, "render_manifest_to_file", _must_not_render)

    await preview_jobs.run_preview_render(None, preview_job.id)

    refreshed_job = await db_session.get(RenderJob, preview_job.id)
    assert refreshed_job.status == "failed"
    assert refreshed_job.output_s3_key is None
    assert "timeline changed before" in (refreshed_job.error or "").lower()


async def test_superseded_preview_is_not_added_to_storage_inventory(db_session, monkeypatch):
    project, production, shots, _render_task = await _seed(db_session)
    preview_job = RenderJob(
        id="rjob_p2_preview_stale_inventory",
        project_id=project.id,
        production_id=production.id,
        user_id=USER_ID,
        status="queued",
        render_purpose="preview",
        timeline_revision=3,
        shot_versions_json={shot.id: shot.generation_id for shot in shots},
    )
    db_session.add(preview_job)
    await db_session.flush()
    _patch_session(monkeypatch, preview_jobs, db_session)

    async def _render_then_supersede(manifest):
        project.metadata_json = {"editor_timeline": _timeline(revision=4)}
        await db_session.flush()
        return manifest.output_s3_key

    async def _available(_output_key):
        return None

    registered: list[str] = []

    async def _record_inventory(_session, **kwargs):
        registered.append(kwargs["storage_key"])

    monkeypatch.setattr(preview_jobs, "render_manifest_to_file", _render_then_supersede)
    monkeypatch.setattr(preview_jobs, "_ensure_preview_available", _available)
    monkeypatch.setattr(preview_jobs, "object_size", lambda _key: 1024)
    monkeypatch.setattr(preview_jobs, "register_stored_file", _record_inventory)

    await preview_jobs.run_preview_render(None, preview_job.id)

    refreshed_job = await db_session.get(RenderJob, preview_job.id)
    inventory = (
        await db_session.execute(
            select(StoredFile).where(StoredFile.source_record_id == preview_job.id)
        )
    ).scalars().all()
    assert refreshed_job.status == "failed"
    assert refreshed_job.output_s3_key is None
    assert registered == []
    assert inventory == []


async def test_late_production_switch_during_render_keeps_prior_preview(db_engine, monkeypatch):
    suffix = uuid4().hex[:10]
    session_factory = async_sessionmaker(db_engine, expire_on_commit=False)
    render_entered = asyncio.Event()
    allow_render_to_finish = asyncio.Event()
    project_id = f"proj_{suffix}"
    preview_id = f"rjob_{suffix}"
    previous_id = f"prior_{suffix}"
    alternate_production_id = f"alt_{suffix}"
    previous_key = f"previews/{USER_ID}/projects/{project_id}/previous.mp4"

    async with session_factory() as setup:
        project, production, shots, _task = await _seed(
            setup,
            suffix=suffix,
            timeline=_timeline(),
            output_s3_key="generations/previous/master.mp4",
        )
        for clip, shot in zip(project.metadata_json["editor_timeline"]["clips"], shots):
            clip["shotId"] = shot.id
        project.metadata_json["editor_timeline"]["audioLayers"][0]["assetId"] = f"asset_music_{suffix}"
        project.metadata_json["editor_timeline"]["assetLayers"][0]["assetId"] = f"asset_image_{suffix}"
        await setup.flush()
        alternate = Production(
            id=alternate_production_id,
            project_id=project.id,
            user_id=USER_ID,
            status="completed",
            planning_status="completed",
            execution_status="completed",
        )
        previous = RenderJob(
            id=previous_id,
            project_id=project.id,
            production_id=production.id,
            user_id=USER_ID,
            status="completed",
            render_purpose="preview",
            timeline_revision=3,
            shot_versions_json={shot.id: shot.generation_id for shot in shots},
            output_s3_key=previous_key,
        )
        current = RenderJob(
            id=preview_id,
            project_id=project.id,
            production_id=production.id,
            user_id=USER_ID,
            status="queued",
            render_purpose="preview",
            timeline_revision=3,
            shot_versions_json={shot.id: shot.generation_id for shot in shots},
        )
        setup.add_all([alternate, previous, current])
        setup.add(StoredFile(
            id=f"sf_{suffix}", user_id=USER_ID, project_id=project.id,
            storage_key=previous_key, category="preview", source_record_type="render_job",
            source_record_id=previous_id, content_type="video/mp4", status="available",
        ))
        await setup.commit()

    @asynccontextmanager
    async def _worker_session():
        async with session_factory() as session:
            await session.execute(text("SELECT set_config('app.is_system_context', 'true', true)"))
            yield session

    async def _pause_during_render(manifest):
        render_entered.set()
        await allow_render_to_finish.wait()
        return manifest.output_s3_key

    monkeypatch.setattr(preview_jobs, "system_session", _worker_session)
    monkeypatch.setattr(preview_jobs, "render_manifest_to_file", _pause_during_render)
    monkeypatch.setattr(preview_jobs, "_ensure_preview_available", lambda _key: asyncio.sleep(0))
    monkeypatch.setattr(preview_jobs, "object_size", lambda _key: 1024)

    worker = asyncio.create_task(preview_jobs.run_preview_render(None, preview_id))
    await asyncio.wait_for(render_entered.wait(), timeout=10)
    try:
        async with session_factory() as editor:
            project = await editor.get(Project, project_id)
            project.current_production_id = alternate_production_id
            await editor.commit()
    finally:
        allow_render_to_finish.set()
    await worker

    async with session_factory() as readback:
        current = await readback.get(RenderJob, preview_id)
        previous = await readback.get(RenderJob, previous_id)
        prior_file = (await readback.execute(
            select(StoredFile).where(StoredFile.source_record_id == previous_id)
        )).scalar_one()
        project = await readback.get(Project, project_id)
        assert current.status == "failed"
        assert current.output_s3_key is None
        assert previous.status == "completed"
        assert previous.output_s3_key == previous_key
        assert prior_file.status == "available"
        assert project.output_s3_key == "generations/previous/master.mp4"

    async with session_factory() as cleanup:
        await cleanup.execute(StoredFile.__table__.delete().where(StoredFile.project_id == project_id))
        await cleanup.execute(RenderJob.__table__.delete().where(RenderJob.project_id == project_id))
        await cleanup.execute(ProductionTask.__table__.delete().where(ProductionTask.project_id == project_id))
        await cleanup.execute(Asset.__table__.delete().where(Asset.project_id == project_id))
        await cleanup.execute(Shot.__table__.delete().where(Shot.project_id == project_id))
        await cleanup.execute(ProductionPlanRecord.__table__.delete().where(ProductionPlanRecord.project_id == project_id))
        await cleanup.execute(Production.__table__.delete().where(Production.project_id == project_id))
        await cleanup.execute(Project.__table__.delete().where(Project.id == project_id))
        await cleanup.execute(Generation.__table__.delete().where(Generation.user_id == USER_ID, Generation.id.like(f"gen%_{suffix}")))
        await cleanup.commit()


async def test_preview_retries_one_confirmed_storage_transport_failure(db_session, monkeypatch):
    project, production, _shots, _render_task = await _seed(db_session)
    preview_job = RenderJob(
        id="rjob_p2_preview_transient", project_id=project.id, production_id=production.id,
        user_id=USER_ID, status="queued", render_purpose="preview", attempt=1,
    )
    db_session.add(preview_job)
    await db_session.flush()
    _patch_session(monkeypatch, preview_jobs, db_session)

    async def _fail_transiently(_manifest):
        cause = EndpointConnectionError(endpoint_url="https://test.invalid")
        raise StorageUnavailableError("transport unavailable") from cause

    queued: list[tuple[str, int]] = []

    async def _enqueue(render_job_id: str, *, attempt: int = 1):
        queued.append((render_job_id, attempt))

    monkeypatch.setattr(preview_jobs, "render_manifest_to_file", _fail_transiently)
    monkeypatch.setattr("app.jobs.queue.enqueue_preview_render", _enqueue)

    await preview_jobs.run_preview_render(None, preview_job.id)

    assert preview_job.status == "queued"
    assert preview_job.attempt == 2
    assert preview_job.current_step == "retry_queued"
    assert queued == [(preview_job.id, 2)]


async def test_preview_does_not_retry_permanent_render_failure(db_session, monkeypatch):
    project, production, _shots, _render_task = await _seed(db_session)
    preview_job = RenderJob(
        id="rjob_p2_preview_permanent", project_id=project.id, production_id=production.id,
        user_id=USER_ID, status="queued", render_purpose="preview", attempt=1,
    )
    db_session.add(preview_job)
    await db_session.flush()
    _patch_session(monkeypatch, preview_jobs, db_session)

    async def _fail_permanently(_manifest):
        raise FfmpegError("invalid source media")

    queued: list[str] = []

    async def _enqueue(render_job_id: str, *, attempt: int = 1):
        queued.append(render_job_id)

    monkeypatch.setattr(preview_jobs, "render_manifest_to_file", _fail_permanently)
    monkeypatch.setattr("app.jobs.queue.enqueue_preview_render", _enqueue)

    await preview_jobs.run_preview_render(None, preview_job.id)

    assert preview_job.status == "failed"
    assert preview_job.attempt == 1
    assert queued == []


async def test_preview_cleanup_keeps_newest_retained_and_own_keys(db_session, monkeypatch):
    """Retention keeps the newest per project, respects the age window, and
    never deletes a key outside the owner's previews/ prefix."""
    project, _production, _shots, _render_task = await _seed(db_session)
    now = datetime.now(UTC)

    def _job(job_id: str, *, age_days: int, key: str) -> RenderJob:
        return RenderJob(
            id=job_id,
            project_id=project.id,
            user_id=USER_ID,
            status="completed",
            render_purpose="preview",
            output_s3_key=key,
            created_at=now - timedelta(days=age_days),
        )

    mid_key = f"previews/{USER_ID}/projects/{project.id}/mid.mp4"
    old_key = f"previews/{USER_ID}/projects/{project.id}/old.mp4"
    foreign_key = f"generations/{USER_ID}/foreign.mp4"
    db_session.add_all([
        _job("rjob_cleanup_mid", age_days=1, key=mid_key),
        _job("rjob_cleanup_old", age_days=10, key=old_key),
        _job("rjob_cleanup_foreign", age_days=10, key=foreign_key),
    ])
    await db_session.flush()

    deleted: list[str] = []
    monkeypatch.setattr(cleanup_jobs, "delete_object", deleted.append)
    _patch_session(monkeypatch, cleanup_jobs, db_session)

    removed = await cleanup_jobs.purge_old_previews(keep_per_project=1, retention_days=7)

    assert removed == 1
    assert deleted == [old_key]
    old_job = await db_session.get(RenderJob, "rjob_cleanup_old")
    mid_job = await db_session.get(RenderJob, "rjob_cleanup_mid")
    foreign_job = await db_session.get(RenderJob, "rjob_cleanup_foreign")
    assert old_job.output_s3_key is None
    assert mid_job.output_s3_key == mid_key
    assert foreign_job.output_s3_key == foreign_key
