"""V2 workflow presets (spec §31, §64). Every route here either:
  (a) builds a workflow-specific prompt/source_facts and hands it to the
      SAME planner.create_production_plan + executor.create_production_for_plan
      path used by ads, product-video, youtube, url-to-video, podcast and presentation, or
  (b) runs the Shorts/Repurpose footage-selection pipeline (not the
      Director), or
  (c) for dubbing, submits directly to the existing, already-working
      /generations/video-translation service call — see
      workflows/dubbing.py's module docstring for why that's a deliberate
      reuse decision, not a missing feature.

No route here contains generation logic of its own — if you're adding a
10th workflow and find yourself writing a new provider call, that
generation logic belongs in services/generation/ or a provider, not here.
"""
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, Header, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.constants import GenerationType, ProjectStatus
from app.dependencies import current_user_id, db_session, require_verified_email
from app.orchestration import executor
from app.orchestration.planner import create_production_plan
from app.services.generation.service import GenerationService
from app.services.movie.service import MovieService
from app.services.storage.inventory import register_stored_file
from app.workflows import ads, dubbing, podcast, presentation, product_video, url_to_video, youtube
from app.workflows.repurpose import RepurposeRequest, repurpose_as_shorts
from app.workflows.shorts import (
    ShortsRequest,
    generate_shorts,
    record_shorts_job,
    shorts_job_state,
)

router = APIRouter(prefix="/workflows", tags=["workflows"], dependencies=[Depends(require_verified_email)])


async def _plan_and_store(session: AsyncSession, user_id: str, title: str, plan_inputs: dict) -> dict:
    movie = MovieService(session)
    reference_keys = plan_inputs.pop("reference_image_s3_keys", [])
    source_url = plan_inputs.pop("source_url", None)
    source_pptx_s3_key = plan_inputs.pop("source_pptx_s3_key", None)
    source_audio_s3_key = plan_inputs.pop("source_audio_s3_key", None)
    project = await movie.create_project(user_id, title, None, "16:9", "1080p")
    project.status = ProjectStatus.PLANNING
    source_key = source_pptx_s3_key or source_audio_s3_key
    if source_key:
        from app.models.temporary_upload import TemporaryUpload
        source_upload = (await session.execute(
            select(TemporaryUpload).where(
                TemporaryUpload.object_key == source_key,
                TemporaryUpload.user_id == user_id,
            ).with_for_update()
        )).scalar_one_or_none()
        if source_upload:
            source_upload.attached_project_id = project.id
            source_upload.attached_at = source_upload.attached_at or datetime.now(UTC)
            await register_stored_file(
                session,
                user_id=user_id,
                project_id=project.id,
                storage_key=source_key,
                category="upload",
                source_record_type="workflow_source",
                source_record_id=source_upload.id,
                content_type=source_upload.verified_content_type,
                size_bytes=source_upload.actual_size_bytes,
            )
    for reference_key in reference_keys:
        await register_stored_file(
            session,
            user_id=user_id,
            project_id=project.id,
            storage_key=reference_key,
            category="upload",
            source_record_type="workflow_reference",
        )
    await session.commit()
    try:
        plan = await create_production_plan(**plan_inputs)
        if reference_keys:
            from app.workflows.planning import attach_source_visual_references
            plan = attach_source_visual_references(plan, reference_keys, source_url=source_url, source_pptx_s3_key=source_pptx_s3_key)
        director_input = {"workflow_title": title}
        if source_url:
            director_input["source_url"] = source_url
        if source_pptx_s3_key:
            director_input["source_pptx_s3_key"] = source_pptx_s3_key
        production = await executor.create_production_for_plan(
            session, user_id, project, plan, director_input=director_input,
        )
    except Exception as exc:
        await session.rollback()
        project.status = ProjectStatus.FAILED
        project.error_message = f"Planning failed: {type(exc).__name__}. Retry the workflow after checking source/provider configuration."
        await session.commit()
        raise
    return {"project_id": project.id, "production_id": production.id, "status": project.status,
            "production_plan": plan.model_dump(mode="json"),
            "source_visual_references": len(reference_keys)}


@router.post("/ads")
async def ads_workflow(body: ads.AdStudioRequest, user_id: str = Depends(current_user_id), session: AsyncSession = Depends(db_session)):
    return await _plan_and_store(session, user_id, f"Ad — {body.product_name}", ads.build_plan_inputs(body))


@router.post("/product-video")
async def product_video_workflow(body: product_video.ProductVideoRequest, user_id: str = Depends(current_user_id), session: AsyncSession = Depends(db_session)):
    return await _plan_and_store(session, user_id, f"Product video — {body.product_name}", product_video.build_plan_inputs(body))


@router.post("/youtube")
async def youtube_workflow(body: youtube.YouTubeRequest, user_id: str = Depends(current_user_id), session: AsyncSession = Depends(db_session)):
    return await _plan_and_store(session, user_id, body.topic[:200], youtube.build_plan_inputs(body))


@router.post("/url-to-video")
async def url_to_video_workflow(body: url_to_video.UrlToVideoRequest, user_id: str = Depends(current_user_id), session: AsyncSession = Depends(db_session)):
    from app.monitoring.metrics import source_extraction_total
    try:
        plan_inputs = await url_to_video.build_plan_inputs(body, user_id=user_id)
    except Exception:
        source_extraction_total.labels("url", "failed").inc()
        raise
    source_extraction_total.labels("url", "success").inc()
    return await _plan_and_store(session, user_id, f"From URL — {body.url[:150]}", plan_inputs)


@router.post("/url-to-video/preview")
async def url_to_video_preview(body: url_to_video.UrlToVideoPreviewRequest, user_id: str = Depends(current_user_id)):
    """Read a URL without importing assets, so the user can review its source."""
    from app.monitoring.metrics import source_extraction_total
    try:
        preview = await url_to_video.preview_article(body.url)
    except Exception:
        source_extraction_total.labels("url_preview", "failed").inc()
        raise
    source_extraction_total.labels("url_preview", "success").inc()
    return preview


@router.post("/podcast")
async def podcast_workflow(body: podcast.PodcastRequest, user_id: str = Depends(current_user_id), session: AsyncSession = Depends(db_session)):
    from app.services.storage.upload_records import require_validated_direct_uploads
    podcast.validate_owned_source_key(body.audio_s3_key, user_id=user_id, input_prefix=settings.s3_input_prefix)
    await require_validated_direct_uploads(session, user_id=user_id, keys=[body.audio_s3_key])
    plan_inputs = await podcast.build_plan_inputs(body, user_id=user_id)
    await require_validated_direct_uploads(
        session, user_id=user_id, keys=[body.audio_s3_key], attach=True,
    )
    return await _plan_and_store(session, user_id, "Podcast video", plan_inputs)


@router.post("/presentation")
async def presentation_workflow(body: presentation.PresentationRequest, user_id: str = Depends(current_user_id), session: AsyncSession = Depends(db_session)):
    from app.monitoring.metrics import source_extraction_total
    from app.services.storage.upload_records import require_validated_direct_uploads
    await require_validated_direct_uploads(session, user_id=user_id, keys=[body.pptx_s3_key])
    try:
        plan_inputs = await presentation.build_plan_inputs(body, user_id=user_id)
    except Exception:
        source_extraction_total.labels("pptx", "failed").inc()
        raise
    await require_validated_direct_uploads(
        session, user_id=user_id, keys=[body.pptx_s3_key], attach=True,
    )
    await session.commit()
    source_extraction_total.labels("pptx", "success").inc()
    return await _plan_and_store(session, user_id, "Presentation video", plan_inputs)


SHORTS_RECOVERY_WINDOW_HOURS = 24


def _short_clip_payload(assets) -> list[dict]:
    return [
        {
            "id": asset.id,
            "s3_key": asset.s3_key,
            "duration_seconds": float(asset.duration_seconds),
            "metadata": asset.asset_metadata,
        }
        for asset in assets
    ]


async def _short_clips_by_id(session: AsyncSession, *, user_id: str, project_id: str, clip_ids: list[str]):
    from app.models.asset import Asset

    if not clip_ids:
        return []
    rows = (await session.execute(
        select(Asset).where(
            Asset.id.in_(clip_ids),
            Asset.project_id == project_id,
            Asset.user_id == user_id,
        )
    )).scalars().all()
    ordered = {asset.id: asset for asset in rows}
    return [ordered[clip_id] for clip_id in clip_ids if clip_id in ordered]


async def _recoverable_shorts_project(session: AsyncSession, *, user_id: str, source_key: str, max_clips: int):
    """Most recent unfinished or finished Shorts run for the same source video."""
    from app.models.project import Project

    cutoff = datetime.now(UTC) - timedelta(hours=SHORTS_RECOVERY_WINDOW_HOURS)
    candidates = (await session.execute(
        select(Project)
        .where(Project.user_id == user_id, Project.created_at >= cutoff)
        .order_by(Project.created_at.desc())
        .limit(25)
    )).scalars().all()
    for project in candidates:
        state = shorts_job_state(project)
        if not state:
            continue
        if state.get("source_key") != source_key:
            continue
        try:
            if int(state.get("max_clips") or 0) != int(max_clips):
                continue
        except (TypeError, ValueError):
            continue
        if state.get("status") in {"processing", "completed"}:
            return project, state
    return None, None


@router.get("/shorts")
async def shorts_status(
    source_video_s3_key: str = Query(min_length=1, max_length=1024),
    max_clips: int = Query(default=5, ge=1, le=10),
    user_id: str = Depends(current_user_id),
    session: AsyncSession = Depends(db_session),
):
    """Read back a persisted Shorts run after a lost or failed response."""
    project, state = await _recoverable_shorts_project(
        session, user_id=user_id, source_key=source_video_s3_key, max_clips=max_clips,
    )
    if project is None or state is None:
        from app.core.exceptions import ProjectNotFoundError

        raise ProjectNotFoundError("No Shorts run was found for that video")
    clips = await _short_clips_by_id(
        session, user_id=user_id, project_id=project.id,
        clip_ids=list(state.get("clip_ids") or []),
    )
    return {
        "project_id": project.id,
        "job_status": state.get("status"),
        "error": state.get("error"),
        "clips": _short_clip_payload(clips),
    }


@router.post("/shorts")
async def shorts_workflow(body: ShortsRequest, user_id: str = Depends(current_user_id), session: AsyncSession = Depends(db_session)):
    from app.services.storage.upload_records import require_validated_direct_uploads
    from app.workflows.shorts import validate_owned_media_key
    validate_owned_media_key(
        body.source_video_s3_key,
        user_id=user_id,
        input_prefix=settings.s3_input_prefix,
    )
    is_direct_upload = body.source_video_s3_key.startswith((
        f"{settings.s3_input_prefix.rstrip('/')}/{user_id}/direct/shortsSource/",
        f"{settings.s3_input_prefix.rstrip('/')}/{user_id}/verified/shortsSource/",
    ))
    if is_direct_upload:
        await require_validated_direct_uploads(
            session, user_id=user_id, keys=[body.source_video_s3_key],
        )
    existing_project, existing_state = await _recoverable_shorts_project(
        session, user_id=user_id, source_key=body.source_video_s3_key, max_clips=body.max_clips,
    )
    if existing_project is not None and existing_state is not None:
        if existing_state.get("status") == "completed":
            clips = await _short_clips_by_id(
                session, user_id=user_id, project_id=existing_project.id,
                clip_ids=list(existing_state.get("clip_ids") or []),
            )
            return {
                "project_id": existing_project.id,
                "job_status": "completed",
                "clips": _short_clip_payload(clips),
            }
        from app.core.exceptions import ShortsJobInProgress

        raise ShortsJobInProgress(
            "A Shorts run for that video is still processing.",
            details={"project_id": existing_project.id},
        )

    movie = MovieService(session)
    project = await movie.create_project(user_id, "Shorts", None, "9:16", "1080p")
    if is_direct_upload:
        await require_validated_direct_uploads(
            session,
            user_id=user_id,
            keys=[body.source_video_s3_key],
            attach=True,
            project_id=project.id,
        )
        from app.models.temporary_upload import TemporaryUpload
        source_upload = (await session.execute(
            select(TemporaryUpload).where(
                TemporaryUpload.object_key == body.source_video_s3_key,
                TemporaryUpload.user_id == user_id,
            )
        )).scalar_one()
        await register_stored_file(
            session,
            user_id=user_id,
            project_id=project.id,
            storage_key=body.source_video_s3_key,
            category="upload",
            source_record_type="workflow_source",
            source_record_id=source_upload.id,
            content_type=source_upload.verified_content_type,
            size_bytes=source_upload.actual_size_bytes,
        )
        await session.commit()
    assets = await generate_shorts(session, user_id, project, body)
    return {
        "project_id": project.id,
        "job_status": "completed",
        "clips": _short_clip_payload(assets),
    }


@router.post("/repurpose/{project_id}")
async def repurpose_workflow(project_id: str, body: RepurposeRequest, user_id: str = Depends(current_user_id), session: AsyncSession = Depends(db_session)):
    project = await MovieService(session).repo.get_owned(project_id, user_id)
    if not project:
        from app.core.exceptions import ProjectNotFoundError
        raise ProjectNotFoundError("Project not found", details={"project_id": project_id})
    assets = await repurpose_as_shorts(session, user_id, project, body)
    return {"project_id": project.id, "clips": [{"id": a.id, "s3_key": a.s3_key, "duration_seconds": float(a.duration_seconds), "metadata": a.asset_metadata} for a in assets]}


@router.post("/dubbing")
async def dubbing_workflow(
    body: dubbing.DubbingRequest,
    idempotency_key: str = Header(..., alias="Idempotency-Key", min_length=1, max_length=128),
    user_id: str = Depends(current_user_id),
    session: AsyncSession = Depends(db_session),
):
    """Unlike the others, this submits directly — see workflows/dubbing.py
    for why it deliberately reuses the existing video-translation service
    call rather than building a new pipeline."""
    model = "video-translate-dub" if body.lip_sync else "video-dub-audio-only"
    return await GenerationService(session).create(
        user_id=user_id, generation_type=GenerationType.VIDEO_TRANSLATION, model_id=model,
        input_s3_key=body.source_video_s3_key, target_language=body.target_language,
        idempotency_key=idempotency_key,
    )
