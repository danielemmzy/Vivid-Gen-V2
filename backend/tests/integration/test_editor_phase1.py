"""Phase 1 editor persistence and read APIs against real PostgreSQL.

Every test runs inside a transaction that is rolled back, so the local dev
database is never mutated beyond ephemeral rows. The module skips cleanly when
Postgres is unreachable (same pattern as tests/integration/test_planning_jobs.py).

Coverage: revision assignment/conflict, v1 compatibility, authorization,
referential validation, project audio assets, shot versions, read-only
estimate, render-job reads, the gated preview endpoint, and the editor-render
queue guards.
"""
from __future__ import annotations

import pytest
import pytest_asyncio
from datetime import UTC, datetime, timedelta
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import settings as app_settings
from app.core.exceptions import (
    AssetEntitlementRequired,
    ExportPricingUnavailable,
    EditorRenderBlocked,
    EditorTimelineConflict,
    EditorTimelineInvalid,
    ForbiddenError,
    InvalidGenerationParamsError,
    PreviewRenderConflict,
    ProjectNotFoundError,
    RenderJobNotFoundError,
    UnsupportedUploadTypeError,
)
from app.models.asset import Asset
from app.models.credit import CreditTransaction
from app.models.generation import Generation
from app.models.production import Production
from app.models.production_task import ProductionTask
from app.models.project import Project, Shot
from app.models.render_job import RenderJob
from app.models.temporary_upload import TemporaryUpload
from app.routers import projects as projects_router
from app.routers.projects import (
    EditorTimelineRequest,
    ProjectAssetRequest,
    create_preview_render,
    create_project_asset,
    estimate_shot,
    get_project,
    get_render_job,
    list_project_assets,
    list_shot_versions,
    render_editor_timeline,
    save_editor_timeline,
)

pytestmark = pytest.mark.integration

USER_ID = "user_editor_phase1"
OTHER_USER_ID = "user_editor_other"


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
    except Exception as exc:  # noqa: BLE001 - missing local DB is a skip, not a failure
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


async def _model_id(session: AsyncSession) -> str:
    value = (
        await session.execute(text("SELECT id FROM core.ai_model LIMIT 1"))
    ).scalar_one_or_none()
    if value is None:
        pytest.skip("No AI model row is seeded in this database")
    return value


async def _project(
    session: AsyncSession,
    *,
    project_id: str = "proj_editor_test",
    user_id: str = USER_ID,
    timeline: dict | None = None,
) -> Project:
    project = Project(
        id=project_id,
        user_id=user_id,
        title="Editor phase 1",
        status="ready",
        metadata_json={"editor_timeline": timeline} if timeline is not None else {},
    )
    session.add(project)
    await session.flush()
    return project


async def _shot(
    session: AsyncSession,
    project_id: str,
    shot_id: str = "shot_editor_1",
    *,
    status: str = "completed",
    generation_id: str | None = None,
    history: list[str] | None = None,
    order_index: int = 0,
) -> Shot:
    shot = Shot(
        id=shot_id,
        project_id=project_id,
        order_index=order_index,
        status=status,
        prompt="A calm product shot",
        duration_seconds=5,
        character_ids=[],
        generation_history=history or [],
        generation_id=generation_id,
    )
    session.add(shot)
    await session.flush()
    return shot


async def _generation(
    session: AsyncSession,
    generation_id: str,
    *,
    user_id: str = USER_ID,
    status: str = "completed",
    output_key: str | None = None,
) -> Generation:
    generation = Generation(
        id=generation_id,
        user_id=user_id,
        type="text_to_video",
        status=status,
        model_id=await _model_id(session),
        output_s3_key=output_key or f"generations/{user_id}/{generation_id}.mp4",
    )
    session.add(generation)
    await session.flush()
    return generation


async def _production(
    session: AsyncSession,
    project_id: str,
    *,
    production_id: str = "prod_editor_test",
    user_id: str = USER_ID,
) -> Production:
    production = Production(
        id=production_id,
        project_id=project_id,
        user_id=user_id,
        status="completed",
        planning_status="completed",
        execution_status="completed",
    )
    session.add(production)
    await session.flush()
    return production


async def _task(
    session: AsyncSession,
    project_id: str,
    production_id: str,
    task_id: str,
    *,
    task_type: str = "scene",
    status: str = "completed",
    user_id: str = USER_ID,
) -> ProductionTask:
    task = ProductionTask(
        id=task_id,
        production_id=production_id,
        project_id=project_id,
        user_id=user_id,
        type=task_type,
        status=status,
    )
    session.add(task)
    await session.flush()
    return task


def _clip(shot_id: str, **overrides) -> dict:
    clip = {
        "id": "clip_1",
        "shotId": shot_id,
        "title": "Shot",
        "prompt": "A calm product shot",
        "duration": 5,
        "trimStart": 0,
        "trimEnd": 0,
        "transition": "none",
        "volume": 100,
        "muted": False,
    }
    clip.update(overrides)
    return clip


def _timeline(shot_id: str, *, revision: int = 0, **overrides) -> dict:
    document = {
        "version": 2,
        "revision": revision,
        "clips": [_clip(shot_id)],
        "textLayers": [],
        "audioLayers": [],
        "assetLayers": [],
        "captions": {"enabled": True},
        "aspectRatio": "16:9",
        "zoom": 1,
        "selectedId": None,
    }
    document.update(overrides)
    return document


def _v1_timeline(shot_id: str) -> dict:
    return {
        "version": 1,
        "clips": [_clip(shot_id, transition="dissolve")],
        "textLayers": [],
        "audioLayers": [],
        "aspectRatio": "16:9",
        "zoom": 1,
        "selectedId": None,
    }


async def test_legacy_v1_save_upgrades_to_v2_and_assigns_revision(db_session):
    await _project(db_session)
    await _shot(db_session, "proj_editor_test")

    response = await save_editor_timeline(
        "proj_editor_test",
        EditorTimelineRequest(timeline=_v1_timeline("shot_editor_1")),
        user_id=USER_ID,
        session=db_session,
    )

    assert response["saved"] is True
    assert response["revision"] == 1
    assert response["editor_timeline"]["version"] == 2
    assert response["editor_timeline"]["revision"] == 1
    assert response["editor_timeline"]["clips"][0]["transition"] == "none"
    assert response["rendered_revision"] is None

    shot = await db_session.get(Shot, "shot_editor_1")
    assert float(shot.timeline_duration_seconds) == 5.0


async def test_v2_requires_base_revision_and_reports_conflicts(db_session):
    stored = _timeline("shot_editor_1", revision=2)
    await _project(db_session, timeline=stored)
    await _shot(db_session, "proj_editor_test")

    with pytest.raises(EditorTimelineConflict) as missing:
        await save_editor_timeline(
            "proj_editor_test",
            EditorTimelineRequest(timeline=_timeline("shot_editor_1")),
            user_id=USER_ID,
            session=db_session,
        )
    assert missing.value.details["required"] == "base_revision"
    assert missing.value.details["current_revision"] == 2

    with pytest.raises(EditorTimelineConflict) as stale:
        await save_editor_timeline(
            "proj_editor_test",
            EditorTimelineRequest(timeline=_timeline("shot_editor_1"), base_revision=1),
            user_id=USER_ID,
            session=db_session,
        )
    assert stale.value.details["current_revision"] == 2
    assert stale.value.details["current_timeline"]["revision"] == 2

    response = await save_editor_timeline(
        "proj_editor_test",
        EditorTimelineRequest(timeline=_timeline("shot_editor_1"), base_revision=2),
        user_id=USER_ID,
        session=db_session,
    )
    assert response["revision"] == 3


async def test_repeated_saves_after_legacy_adoption_keep_succeeding(db_session):
    """The legacy editor now echoes the revision it received back as its base.

    A project with no stored document takes a legacy save (no `base_revision`),
    and every later save sends the previously returned revision — the exact
    sequence `frontend/src/components/projects/studio-editor.tsx` performs.
    """
    await _project(db_session)
    await _shot(db_session, "proj_editor_test")

    first = await save_editor_timeline(
        "proj_editor_test",
        EditorTimelineRequest(timeline=_v1_timeline("shot_editor_1")),
        user_id=USER_ID,
        session=db_session,
    )
    assert first["revision"] == 1

    second = await save_editor_timeline(
        "proj_editor_test",
        EditorTimelineRequest(
            timeline=_timeline("shot_editor_1"), base_revision=first["revision"]
        ),
        user_id=USER_ID,
        session=db_session,
    )
    assert second["revision"] == 2

    third = await save_editor_timeline(
        "proj_editor_test",
        EditorTimelineRequest(
            timeline=_timeline("shot_editor_1"), base_revision=second["revision"]
        ),
        user_id=USER_ID,
        session=db_session,
    )
    assert third["revision"] == 3


async def test_save_is_scoped_to_the_project_owner(db_session):
    await _project(db_session, user_id=OTHER_USER_ID)
    await _shot(db_session, "proj_editor_test")

    with pytest.raises(ProjectNotFoundError):
        await save_editor_timeline(
            "proj_editor_test",
            EditorTimelineRequest(timeline=_v1_timeline("shot_editor_1")),
            user_id=USER_ID,
            session=db_session,
        )


async def test_save_rejects_foreign_shots_and_generations(db_session):
    await _project(db_session)
    await _shot(db_session, "proj_editor_test")

    with pytest.raises(EditorTimelineInvalid) as unknown_shot:
        await save_editor_timeline(
            "proj_editor_test",
            EditorTimelineRequest(timeline=_v1_timeline("shot_not_here")),
            user_id=USER_ID,
            session=db_session,
        )
    assert unknown_shot.value.details["errors"][0]["path"] == "clips.0.shotId"

    with pytest.raises(EditorTimelineInvalid) as unknown_generation:
        await save_editor_timeline(
            "proj_editor_test",
            EditorTimelineRequest(
                timeline=_timeline("shot_editor_1", clips=[_clip("shot_editor_1", generationId="gen_other")])
            ),
            user_id=USER_ID,
            session=db_session,
        )
    assert unknown_generation.value.details["errors"][0]["path"] == "clips.0.generationId"


async def test_save_rejects_audio_assets_outside_the_project_or_with_raw_keys(db_session):
    await _project(db_session)
    await _project(db_session, project_id="proj_other", user_id=USER_ID)
    await _shot(db_session, "proj_editor_test")
    foreign_asset = Asset(
        id="asset_foreign",
        project_id="proj_other",
        user_id=USER_ID,
        type="audio",
        source="upload",
        s3_key=f"uploads/{USER_ID}/editor/foreign.mp3",
        mime_type="audio/mpeg",
    )
    db_session.add(foreign_asset)
    await db_session.flush()

    for asset_id in ("asset_foreign", f"uploads/{USER_ID}/editor/raw.mp3"):
        with pytest.raises(EditorTimelineInvalid) as invalid:
            await save_editor_timeline(
                "proj_editor_test",
                EditorTimelineRequest(
                    timeline=_timeline(
                        "shot_editor_1",
                        audioLayers=[{"id": "a1", "assetId": asset_id, "kind": "music", "duration": 5}],
                    )
                ),
                user_id=USER_ID,
                session=db_session,
            )
        assert invalid.value.details["errors"][0]["path"] == "audioLayers.0.assetId"


async def test_save_accepts_an_owned_project_audio_asset(db_session):
    await _project(db_session)
    await _shot(db_session, "proj_editor_test")
    asset = Asset(
        id="asset_own",
        project_id="proj_editor_test",
        user_id=USER_ID,
        type="audio",
        source="upload",
        s3_key=f"uploads/{USER_ID}/editor/own.mp3",
        mime_type="audio/mpeg",
    )
    db_session.add(asset)
    await db_session.flush()

    response = await save_editor_timeline(
        "proj_editor_test",
        EditorTimelineRequest(
            timeline=_timeline(
                "shot_editor_1",
                audioLayers=[{"id": "a1", "assetId": "asset_own", "kind": "music", "duration": 5}],
            )
        ),
        user_id=USER_ID,
        session=db_session,
    )
    assert response["revision"] == 1
    assert response["editor_timeline"]["audioLayers"][0]["assetId"] == "asset_own"


async def test_premium_assets_require_entitlement_on_save(db_session, monkeypatch):
    await _project(db_session)
    await _shot(db_session, "proj_editor_test")

    def _deny(manifest, asset_id, *, premium_assets, allow_deprecated=False):
        raise AssetEntitlementRequired(
            "Premium asset", details={"asset_id": asset_id, "tier": "premium"}
        )

    monkeypatch.setattr(projects_router, "require_asset", _deny)
    monkeypatch.setattr(projects_router, "load_manifest", lambda: object())

    with pytest.raises(AssetEntitlementRequired):
        await save_editor_timeline(
            "proj_editor_test",
            EditorTimelineRequest(
                timeline=_timeline(
                    "shot_editor_1",
                    assetLayers=[{"id": "l1", "assetId": "lib_premium_demo", "duration": 3}],
                )
            ),
            user_id=USER_ID,
            session=db_session,
        )


async def test_project_audio_assets_validated_and_idempotent(db_session, monkeypatch):
    await _project(db_session)

    empty = await list_project_assets("proj_editor_test", user_id=USER_ID, session=db_session)
    assert empty == {"assets": [], "kind": "audio"}

    with pytest.raises(ForbiddenError):
        await create_project_asset(
            "proj_editor_test",
            ProjectAssetRequest(
                key="uploads/someone_else/editor/track.mp3",
                file_name="track.mp3",
                mime_type="audio/mpeg",
            ),
            user_id=USER_ID,
            session=db_session,
        )

    with pytest.raises(UnsupportedUploadTypeError):
        await create_project_asset(
            "proj_editor_test",
            ProjectAssetRequest(
                key=f"uploads/{USER_ID}/editor/cover.png",
                file_name="cover.png",
                mime_type="image/png",
            ),
            user_id=USER_ID,
            session=db_session,
        )

    staging_key = f"uploads/{USER_ID}/direct/editorAudio/legacy-stage.mp3"
    db_session.add(TemporaryUpload(
        id="upload_editor_audio_staging",
        user_id=USER_ID,
        object_key=staging_key,
        purpose="editorAudio",
        declared_size_bytes=1024,
        actual_size_bytes=1024,
        declared_content_type="audio/mpeg",
        verified_content_type="audio/mpeg",
        status="validated",
        expires_at=datetime.now(UTC) + timedelta(hours=24),
        validated_at=datetime.now(UTC),
    ))
    await db_session.flush()
    with pytest.raises(InvalidGenerationParamsError, match="Verify this upload"):
        await create_project_asset(
            "proj_editor_test",
            ProjectAssetRequest(
                key=staging_key,
                file_name="legacy-stage.mp3",
                mime_type="audio/mpeg",
            ),
            user_id=USER_ID,
            session=db_session,
        )

    monkeypatch.setattr(projects_router, "object_exists", lambda key: True)
    monkeypatch.setattr(projects_router, "object_size", lambda key: 1024)

    async def _measured(key: str) -> float:
        return 12.5

    monkeypatch.setattr(projects_router, "_measure_uploaded_duration", _measured)

    body = ProjectAssetRequest(
        key=f"uploads/{USER_ID}/editor/track.mp3",
        file_name="My Track.mp3",
        mime_type="audio/mpeg",
        duration_seconds=99,
    )
    db_session.add(TemporaryUpload(
        id="upload_editor_audio",
        user_id=USER_ID,
        object_key=body.key,
        purpose="editor",
        declared_size_bytes=1024,
        actual_size_bytes=1024,
        declared_content_type="audio/mpeg",
        verified_content_type="audio/mpeg",
        status="validated",
        expires_at=datetime.now(UTC) + timedelta(hours=24),
        validated_at=datetime.now(UTC),
    ))
    await db_session.flush()
    created = await create_project_asset(
        "proj_editor_test", body, user_id=USER_ID, session=db_session
    )
    assert created["asset"]["type"] == "audio"
    assert created["asset"]["duration_seconds"] == 12.5
    assert created["asset"]["file_name"] == "My Track.mp3"

    repeated = await create_project_asset(
        "proj_editor_test", body, user_id=USER_ID, session=db_session
    )
    assert repeated["idempotent"] is True
    assert repeated["asset"]["id"] == created["asset"]["id"]

    listed = await list_project_assets("proj_editor_test", user_id=USER_ID, session=db_session)
    assert [asset["id"] for asset in listed["assets"]] == [created["asset"]["id"]]


async def test_project_audio_registration_race_keeps_one_row(db_session, monkeypatch):
    """A concurrent request that wins the insert must not produce a 500/dupe."""
    await _project(db_session)
    key = f"uploads/{USER_ID}/editor/race.mp3"
    winner = Asset(
        id="asset_audio_race_winner",
        project_id="proj_editor_test",
        user_id=USER_ID,
        type="audio",
        source="upload",
        s3_key=key,
        mime_type="audio/mpeg",
        duration_seconds=12.5,
        asset_metadata={"file_name": "race.mp3"},
    )
    db_session.add(winner)
    db_session.add(TemporaryUpload(
        id="upload_editor_audio_race",
        user_id=USER_ID,
        object_key=key,
        purpose="editor",
        declared_size_bytes=1024,
        actual_size_bytes=1024,
        declared_content_type="audio/mpeg",
        verified_content_type="audio/mpeg",
        status="attached",
        expires_at=datetime.now(UTC) + timedelta(hours=24),
        validated_at=datetime.now(UTC),
        attached_project_id="proj_editor_test",
        attached_at=datetime.now(UTC),
    ))
    await db_session.flush()

    monkeypatch.setattr(projects_router, "object_exists", lambda key: True)
    monkeypatch.setattr(projects_router, "object_size", lambda key: 1024)

    async def _measured(key: str) -> float:
        return 12.5

    monkeypatch.setattr(projects_router, "_measure_uploaded_duration", _measured)

    original_lookup = projects_router._find_project_asset
    calls = {"count": 0}

    async def _miss_first(*args, **kwargs):
        calls["count"] += 1
        if calls["count"] == 1:
            return None  # pretend the winning transaction was not visible yet
        return await original_lookup(*args, **kwargs)

    monkeypatch.setattr(projects_router, "_find_project_asset", _miss_first)

    result = await create_project_asset(
        "proj_editor_test",
        ProjectAssetRequest(key=key, file_name="race.mp3", mime_type="audio/mpeg"),
        user_id=USER_ID,
        session=db_session,
    )

    assert result["idempotent"] is True
    assert result["asset"]["id"] == winner.id
    rows = (
        await db_session.execute(
            select(Asset).where(Asset.project_id == "proj_editor_test", Asset.s3_key == key)
        )
    ).scalars().all()
    assert [row.id for row in rows] == [winner.id]


async def test_versions_list_is_scoped_and_marks_the_selection(db_session):
    await _project(db_session)
    await _generation(db_session, "gen_old")
    await _generation(db_session, "gen_new")
    await _shot(
        db_session,
        "proj_editor_test",
        generation_id="gen_new",
        history=["gen_old"],
    )

    payload = await list_shot_versions(
        "proj_editor_test", "shot_editor_1", user_id=USER_ID, session=db_session
    )
    assert payload["selected_generation_id"] == "gen_new"
    assert [version["id"] for version in payload["versions"]] == ["gen_new", "gen_old"]
    assert payload["versions"][0]["selected"] is True
    assert payload["versions"][1]["selected"] is False
    assert f"/generations/{USER_ID}/" in payload["versions"][0]["preview_url"]

    with pytest.raises(ProjectNotFoundError):
        await list_shot_versions(
            "proj_editor_test", "shot_editor_1", user_id=OTHER_USER_ID, session=db_session
        )


async def test_shot_estimate_is_read_only(db_session):
    await _project(db_session)
    await _shot(db_session, "proj_editor_test")
    before = (await db_session.execute(select(func.count()).select_from(CreditTransaction))).scalar_one()

    estimate = await estimate_shot(
        "proj_editor_test", "shot_editor_1", user_id=USER_ID, session=db_session
    )
    after = (await db_session.execute(select(func.count()).select_from(CreditTransaction))).scalar_one()

    assert estimate["read_only"] is True
    assert estimate["credits"] >= 0
    assert estimate["duration_seconds"] == 5
    assert estimate["shot_id"] == "shot_editor_1"
    assert before == after


async def test_get_project_exposes_the_editor_read_model(db_session):
    await _project(db_session, timeline=_timeline("shot_editor_1", revision=3))
    await _generation(db_session, "gen_done")
    await _shot(db_session, "proj_editor_test", generation_id="gen_done")
    captions = Asset(
        id="asset_captions",
        project_id="proj_editor_test",
        user_id=USER_ID,
        type="captions",
        source="render",
        s3_key=f"generations/{USER_ID}/captions.srt",
        mime_type="application/x-subrip",
    )
    job = RenderJob(
        id="rj_master",
        project_id="proj_editor_test",
        user_id=USER_ID,
        status="completed",
        render_purpose="master",
        timeline_revision=3,
        shot_versions_json={"shot_editor_1": "gen_done"},
        output_s3_key=f"generations/{USER_ID}/projects/proj_editor_test/renders/rj_master/master.mp4",
        duration_seconds=5,
        progress_percent=100,
    )
    db_session.add_all([captions, job])
    await db_session.flush()

    payload = await get_project("proj_editor_test", user_id=USER_ID, session=db_session)

    assert payload["edit_unlocked"] is True
    assert payload["captions_available"] is True
    assert payload["asset_catalog_version"]
    assert payload["latest_render"]["id"] == "rj_master"
    assert payload["latest_render"]["timeline_revision"] == 3
    assert payload["timeline_revision"] == 3
    assert payload["rendered_revision"] is None
    assert f"/generations/{USER_ID}/" in payload["shots"][0]["preview_url"]


async def test_v1_project_still_loads_without_a_v2_document(db_session):
    await _project(db_session, timeline=_v1_timeline("shot_editor_1"))
    await _shot(db_session, "proj_editor_test")

    payload = await get_project("proj_editor_test", user_id=USER_ID, session=db_session)

    assert payload["editor_timeline"]["version"] == 1
    assert payload["timeline_revision"] == 0
    assert payload["latest_render"] is None
    assert payload["edit_unlocked"] is False  # no generation yet


async def test_render_job_detail_is_scoped(db_session):
    await _project(db_session)
    await _project(db_session, project_id="proj_editor_other")
    job = RenderJob(
        id="rj_detail",
        project_id="proj_editor_test",
        user_id=USER_ID,
        status="failed",
        render_purpose="preview",
        timeline_revision=7,
        shot_versions_json={"shot_editor_1": "gen_done"},
        manifest_json={"truncated": True},
        error="renderer exploded",
    )
    db_session.add(job)
    await db_session.flush()

    payload = await get_render_job(
        "proj_editor_test", "rj_detail", user_id=USER_ID, session=db_session
    )
    assert payload["purpose"] == "preview"
    assert payload["timeline_revision"] == 7
    assert payload["shot_versions"] == {"shot_editor_1": "gen_done"}
    assert payload["truncated"] is True
    # Internal renderer diagnostics must not be exposed through the customer
    # project read model. Keep the scoped lookup assertion while pinning the
    # safe public projection.
    assert payload["error"] == (
        "This project could not be completed. Your saved work is safe. "
        "Try again or contact support if the problem continues."
    )
    assert "renderer exploded" not in payload["error"]

    with pytest.raises(ProjectNotFoundError):
        await get_render_job(
            "proj_editor_test", "rj_detail", user_id=OTHER_USER_ID, session=db_session
        )

    with pytest.raises(RenderJobNotFoundError):
        await get_render_job(
            "proj_editor_test", "rj_missing", user_id=USER_ID, session=db_session
        )


async def test_preview_render_requires_a_timeline_and_a_production(db_session):
    await _project(db_session)
    await _shot(db_session, "proj_editor_test")

    with pytest.raises(EditorRenderBlocked) as no_timeline:
        await create_preview_render(
            "proj_editor_test", user_id=USER_ID, session=db_session
        )
    assert no_timeline.value.details["reason"] == "no_clips"

    project = await db_session.get(Project, "proj_editor_test")
    project.metadata_json = {"editor_timeline": _timeline("shot_editor_1")}
    await db_session.flush()

    with pytest.raises(EditorRenderBlocked) as no_production:
        await create_preview_render(
            "proj_editor_test", user_id=USER_ID, session=db_session
        )
    assert no_production.value.details["reason"] == "no_production"

    jobs = (
        await db_session.execute(
            select(RenderJob).where(RenderJob.project_id == "proj_editor_test")
        )
    ).scalars().all()
    assert jobs == []


async def test_preview_render_queues_a_job_without_touching_master_or_credits(
    db_session, monkeypatch
):
    project, _production, _render_task = await _renderable_project(db_session)
    await _shot(db_session, project.id)

    enqueued: list[str] = []

    async def _enqueue(render_job_id: str) -> None:
        enqueued.append(render_job_id)

    monkeypatch.setattr(projects_router, "enqueue_preview_render", _enqueue)

    before_master = project.output_s3_key
    before_status = project.status
    before_credits = (
        await db_session.execute(select(func.count()).select_from(CreditTransaction))
    ).scalar_one()

    response = await create_preview_render(
        project.id, user_id=USER_ID, session=db_session
    )

    assert response["purpose"] == "preview"
    assert response["preview_max_seconds"] == app_settings.preview_render_max_seconds
    job = await db_session.get(RenderJob, response["render_job_id"])
    assert job is not None
    assert job.render_purpose == "preview"
    assert job.status == "queued"
    assert job.timeline_revision == 0
    assert enqueued == [job.id]

    refreshed = await db_session.get(Project, project.id)
    assert refreshed.output_s3_key == before_master
    assert refreshed.status == before_status
    after_credits = (
        await db_session.execute(select(func.count()).select_from(CreditTransaction))
    ).scalar_one()
    assert after_credits == before_credits


async def test_preview_render_is_single_flight(db_session):
    await _project(db_session, timeline=_timeline("shot_editor_1"))
    await _shot(db_session, "proj_editor_test")
    active = RenderJob(
        id="rj_active_preview",
        project_id="proj_editor_test",
        user_id=USER_ID,
        status="rendering",
        render_purpose="preview",
    )
    db_session.add(active)
    await db_session.flush()

    with pytest.raises(PreviewRenderConflict) as conflict:
        await create_preview_render(
            "proj_editor_test", user_id=USER_ID, session=db_session
        )
    assert conflict.value.details["render_job_id"] == "rj_active_preview"


async def test_free_preview_allowance_counts_only_a_completed_preview(db_session):
    project, _production_row, _render_task_row = await _renderable_project(db_session)
    await _shot(db_session, project.id)
    used = RenderJob(
        id="rj_completed_preview",
        project_id=project.id,
        user_id=USER_ID,
        status="completed",
        render_purpose="preview",
        output_s3_key=f"previews/{USER_ID}/projects/{project.id}/sample.mp4",
    )
    db_session.add(used)
    await db_session.flush()

    with pytest.raises(EditorRenderBlocked) as blocked:
        await create_preview_render(project.id, user_id=USER_ID, session=db_session)

    assert blocked.value.details["reason"] == "preview_allowance_used"
    assert blocked.value.details["render_job_id"] == used.id


async def test_failed_preview_does_not_consume_free_preview_allowance(db_session, monkeypatch):
    project, _production_row, _render_task_row = await _renderable_project(db_session)
    await _shot(db_session, project.id)
    db_session.add(RenderJob(
        id="rj_failed_preview",
        project_id=project.id,
        user_id=USER_ID,
        status="failed",
        render_purpose="preview",
    ))
    await db_session.flush()

    async def _enqueue(_render_job_id: str) -> None:
        return None

    monkeypatch.setattr(projects_router, "enqueue_preview_render", _enqueue)
    response = await create_preview_render(project.id, user_id=USER_ID, session=db_session)

    assert response["purpose"] == "preview"


async def test_preview_render_rejects_locked_clips(db_session):
    project, _production_row, _render_task_row = await _renderable_project(db_session)
    await _shot(db_session, project.id, status="processing")

    with pytest.raises(EditorRenderBlocked) as locked:
        await create_preview_render(
            project.id, user_id=USER_ID, session=db_session
        )
    assert locked.value.details["reason"] == "locked_clips"


async def _renderable_project(db_session, *, timeline: dict | None = None):
    """A project with an owned production and one completed scene task."""
    project = await _project(
        db_session, timeline=timeline or _timeline("shot_editor_1")
    )
    production = await _production(db_session, project.id)
    project.current_production_id = production.id
    await _task(db_session, project.id, production.id, "task_scene")
    render_task = await _task(
        db_session,
        project.id,
        production.id,
        "task_render",
        task_type="render",
        status="completed",
    )
    await db_session.flush()
    return project, production, render_task


async def test_render_editor_is_unavailable_without_approved_export_pricing(db_session):
    await _project(db_session, timeline=_timeline("shot_editor_1"))
    await _shot(db_session, "proj_editor_test")

    with pytest.raises(ExportPricingUnavailable):
        await render_editor_timeline(
            "proj_editor_test", user_id=USER_ID, session=db_session
        )


async def test_render_editor_unavailable_does_not_change_production_or_tasks(db_session):
    project, production, render_task = await _renderable_project(db_session)
    await _shot(db_session, project.id)
    await _task(
        db_session, project.id, production.id, "task_voice", task_type="voice", status="running"
    )

    with pytest.raises(ExportPricingUnavailable):
        await render_editor_timeline(project.id, user_id=USER_ID, session=db_session)

    assert (await db_session.get(ProductionTask, "task_voice")).status == "running"
    assert render_task.status == "completed"
    assert production.status == "completed"


async def test_render_editor_unavailable_does_not_mutate_invalid_or_locked_timeline(db_session):
    project, _production_row, _render_task_row = await _renderable_project(
        db_session, timeline={"version": 2, "revision": 1, "clips": []}
    )
    await _shot(db_session, project.id)

    with pytest.raises(ExportPricingUnavailable):
        await render_editor_timeline(project.id, user_id=USER_ID, session=db_session)

    project.metadata_json = {"editor_timeline": _timeline("shot_editor_1")}
    shot = await db_session.get(Shot, "shot_editor_1")
    shot.status = "processing"
    await db_session.flush()

    with pytest.raises(ExportPricingUnavailable):
        await render_editor_timeline(project.id, user_id=USER_ID, session=db_session)
    assert shot.status == "processing"


async def test_render_editor_never_queues_without_approved_pricing(db_session, monkeypatch):
    project, production, render_task = await _renderable_project(db_session)
    await _shot(db_session, project.id)

    calls: list[str] = []

    async def _start(session, production_id: str) -> int:
        calls.append(production_id)
        task = await session.get(ProductionTask, "task_render")
        task.render_job_id = "rj_queued"
        return 1

    monkeypatch.setattr(projects_router.scheduler, "start_production", _start)

    with pytest.raises(ExportPricingUnavailable):
        await render_editor_timeline(project.id, user_id=USER_ID, session=db_session)

    assert calls == []
    refreshed = await db_session.get(ProductionTask, "task_render")
    assert refreshed.status == "completed"
    assert refreshed.id == render_task.id
    refreshed_production = await db_session.get(Production, production.id)
    assert refreshed_production.status == "completed"
    refreshed_project = await db_session.get(Project, project.id)
    assert refreshed_project.status == "ready"
