from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.constants import RenderJobStatus
from app.jobs import cleanup as cleanup_job
from app.jobs import preview as preview_job
from app.models.ai_model import AIModel
from app.models.generation import Generation
from app.models.production import Production
from app.models.project import Project, Shot
from app.models.render_job import RenderJob
from app.models.stored_file import StoredFile
from app.orchestration.render_manifest import RenderManifest, VideoTrack

pytestmark = pytest.mark.integration


def _factory(engine):
    return async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


def _plan():
    return {
        "project_type": "video",
        "title": "Preview race",
        "duration_seconds": 5,
        "scenes": [
            {
                "scene_number": 1,
                "duration_seconds": 5,
                "purpose": "product",
                "visual_prompt": "A simple test frame",
            }
        ],
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["timeline", "shot", "production"])
async def test_preview_refreshes_locked_snapshot_after_concurrent_editor_commit(
    db_engine, as_system, monkeypatch, change,
):
    project_id = "proj_preview_race_" + uuid4().hex
    production_id = "prod_preview_race_" + uuid4().hex
    shot_id = "shot_preview_race_" + uuid4().hex
    model_id = "model_preview_race_" + uuid4().hex[:30]
    render_job_id = "render_preview_race_" + uuid4().hex
    user_id = "user_preview_race_" + uuid4().hex
    output_key = f"previews/{user_id}/projects/{project_id}/preview_r3_{render_job_id}.mp4"
    factory = _factory(db_engine)

    async with factory() as seed:
        await as_system(seed)
        project = Project(
            id=project_id,
            user_id=user_id,
            title="Preview race",
            status="ready",
            aspect_ratio="16:9",
            resolution="720p",
            metadata_json={"editor_timeline": {"version": 2, "revision": 3}},
        )
        seed.add(project)
        await seed.flush()
        production = Production(
            id=production_id,
            project_id=project_id,
            user_id=user_id,
            status="completed",
            execution_status="completed",
        )
        seed.add(production)
        await seed.flush()
        project.current_production_id = production_id
        seed.add(AIModel(
            id=model_id,
            provider="test",
            provider_model_id=model_id,
            name="Preview race test model",
            generation_type="video",
            pricing_unit="second",
            provider_price_usd=0,
            capabilities={},
        ))
        seed.add(Shot(
            id=shot_id,
            project_id=project_id,
            production_id=production_id,
            order_index=0,
            scene_number=1,
            status="completed",
            prompt="A simple test frame",
            duration_seconds=5,
            generation_id=None,
        ))
        seed.add(RenderJob(
            id=render_job_id,
            project_id=project_id,
            production_id=production_id,
            user_id=user_id,
            status=RenderJobStatus.QUEUED,
            render_purpose="preview",
            timeline_revision=3,
            shot_versions_json={shot_id: None},
        ))
        await seed.commit()

    worker_ready = asyncio.Event()
    continue_render = asyncio.Event()
    registered: list[str] = []
    discarded: list[str] = []
    worker_session = factory()

    @asynccontextmanager
    async def worker_system_session():
        await as_system(worker_session)
        yield worker_session

    async def render_during_editor_edit(_manifest):
        worker_ready.set()
        await asyncio.wait_for(continue_render.wait(), timeout=5)
        return output_key

    async def assemble_manifest(_session, _production, _plan, **_kwargs):
        return RenderManifest(
            project_id=project_id,
            video_tracks=[VideoTrack(asset_id="test", s3_key="synthetic.mp4", order=0, duration_seconds=5)],
            target_duration_seconds=5,
            output_s3_key=output_key,
        )

    async def load_plan(_session, _production_id):
        return SimpleNamespace(plan_json=_plan())

    async def record_inventory(_session, **kwargs):
        registered.append(kwargs["storage_key"])

    def discard_output(key):
        discarded.append(key)
        if change == "timeline" and len(discarded) == 1:
            raise RuntimeError("simulated temporary storage failure")

    @asynccontextmanager
    async def cleanup_system_session():
        async with factory() as cleanup_session:
            await as_system(cleanup_session)
            yield cleanup_session

    monkeypatch.setattr(preview_job, "system_session", worker_system_session)
    monkeypatch.setattr(
        preview_job,
        "load_plan_record",
        load_plan,
    )
    monkeypatch.setattr(preview_job.render_manifest_builder, "assemble_manifest_from_tasks", assemble_manifest)
    monkeypatch.setattr(preview_job, "render_manifest_to_file", render_during_editor_edit)
    monkeypatch.setattr(preview_job, "_ensure_preview_available", lambda _key: asyncio.sleep(0))
    monkeypatch.setattr(preview_job, "object_size", lambda _key: 128)
    monkeypatch.setattr(preview_job, "register_stored_file", record_inventory)
    monkeypatch.setattr(preview_job, "delete_object", discard_output)
    monkeypatch.setattr(cleanup_job, "delete_object", discard_output)
    monkeypatch.setattr(cleanup_job, "system_session", cleanup_system_session)

    worker = asyncio.create_task(preview_job.run_preview_render(None, render_job_id))
    try:
        await asyncio.wait_for(worker_ready.wait(), timeout=5)
        async with factory() as editor:
            await as_system(editor)
            project = await editor.get(Project, project_id)
            if change == "timeline":
                project.metadata_json = {"editor_timeline": {"version": 2, "revision": 4}}
            elif change == "shot":
                generation_id = "gen_preview_race_" + uuid4().hex
                editor.add(Generation(
                    id=generation_id,
                    user_id=user_id,
                    type="video",
                    status="completed",
                    model_id=model_id,
                    project_id=project_id,
                    production_id=production_id,
                    shot_id=shot_id,
                ))
                await editor.flush()
                shot = await editor.get(Shot, shot_id)
                shot.generation_id = generation_id
            else:
                replacement = Production(
                    id="prod_preview_replacement_" + uuid4().hex,
                    project_id=project_id,
                    user_id=user_id,
                    status="completed",
                    execution_status="completed",
                )
                editor.add(replacement)
                await editor.flush()
                project.current_production_id = replacement.id
            await editor.commit()
        continue_render.set()
        await asyncio.wait_for(worker, timeout=8)
    finally:
        continue_render.set()
        await worker_session.close()

    async with factory() as verify:
        await as_system(verify)
        stored_job = await verify.get(RenderJob, render_job_id)
        inventory = (await verify.execute(
            select(StoredFile).where(StoredFile.source_record_id == render_job_id)
        )).scalars().all()

    assert stored_job.status == RenderJobStatus.FAILED
    assert stored_job.output_s3_key is None
    assert "changed during" in (stored_job.error or "").lower()
    assert registered == []
    assert inventory == []
    if change == "timeline":
        assert discarded == [output_key]
        assert await cleanup_job.purge_old_previews() == 1
        assert discarded == [output_key, output_key]
        async with factory() as verify_cleanup:
            await as_system(verify_cleanup)
            cleaned_job = await verify_cleanup.get(RenderJob, render_job_id)
        assert cleaned_job.manifest_json["superseded_output_discarded"] is True
    else:
        assert discarded == [output_key]
        assert stored_job.manifest_json["superseded_output_discarded"] is True
