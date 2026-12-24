"""The movie/storyboard feature's API surface: create a project, add
characters (reference sheets for identity consistency), add shots, submit
shots for generation, and check assembly status. See
services/movie/service.py for the orchestration this delegates to.

V2 additions (plan / approve-plan / generate): the AI Director surface.
POST /plan calls the LLM and stores a ProductionPlan without spending any
credits or creating any Shots — round 3 (gap-closure) also creates the
first-class Production this now always goes through (see models/
production.py). POST /approve-plan turns that plan (or an edited version
of it the caller submits) into real Shot rows AND the real dependency DAG
(orchestration/dag.py) — still no credits spent, nothing enqueued.
POST /generate is the one that actually spends credits: it reserves the
ProductionBudget and starts the DAG scheduler (orchestration/scheduler.py),
which enqueues whichever tasks are currently ready and lets task
completion drive everything downstream from there — it does NOT
synchronously submit every shot itself the way it did before round 3.
This three-step split exists specifically so a user can see and edit a
plan before anything costs money (spec §16, §53)."""
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated, Any, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.constants import (
    PlanningJobStatus,
    ProductionStatus,
    ProductionTaskStatus,
    ProductionTaskType,
    ProjectStatus,
    RenderJobStatus,
)
from app.core.exceptions import (
    AssetEntitlementRequired,
    AssetNotFoundError,
    EditorRenderBlocked,
    EditorTimelineConflict,
    EditorTimelineInvalid,
    ForbiddenError,
    InvalidGenerationParamsError,
    PlanningJobNotFoundError,
    PlanValidationError,
    PreviewRenderConflict,
    ProjectNotFoundError,
    RenderJobNotFoundError,
    ShotNotFoundError,
    UnsupportedUploadTypeError,
    VividGenError,
)
from app.dependencies import current_user_id, db_session, require_verified_email
from app.jobs.queue import enqueue_preview_render
from app.mappers.project import public_project_error_message, public_workflow_error_message
from app.models.asset import Asset
from app.models.brand_kit import BrandKit
from app.models.generation import Generation
from app.models.production import Production
from app.models.project import Project
from app.models.render_job import RenderJob
from app.models.temporary_upload import TemporaryUpload
from app.orchestration import dag, executor, scheduler
from app.orchestration.plan_normalizer import normalize_plan_for_render
from app.orchestration.plan_validator import validate_plan
from app.orchestration.production_plan import ProductionPlan
from app.orchestration.scheduler import start_production
from app.services.asset_library.catalog import (
    load_manifest,
    parse_asset_reference,
    premium_assets_allowed,
    require_asset,
)
from app.services.credits.service import CreditService
from app.services.editor import snapshot
from app.services.editor.timeline import prepare_timeline_save, stored_revision
from app.services.entitlements import get_user_entitlement
from app.services.generation.pricing import estimate_reservation
from app.services.movie.service import MovieService
from app.services.planning import (
    PlanRequest,
    latest_planning_job,
    load_planning_job,
    planning_job_dict,
    run_plan,
    start_planning_job,
)
from app.services.production.budget_service import ProductionBudgetService
from app.services.providers.fal.catalog import get_model, movie_shot_models
from app.services.storage.inventory import register_stored_file
from app.services.storage.s3 import (
    DownloadTooLargeError,
    download_to_path,
    object_exists,
    object_size,
    presign_download,
)

router = APIRouter(prefix="/projects", tags=["projects"], dependencies=[Depends(require_verified_email)])


class CreateProjectRequest(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str | None = None
    aspect_ratio: str = "16:9"
    resolution: str = "1080p"


class UpdateProjectRequest(BaseModel):
    """Partial update for a project's user-editable fields.

    Optional fields plus `exclude_unset` mean a title-only request cannot blank
    the description, and `description: null` is how a caller clears it.
    """

    title: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=2000)


class CreateCharacterRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str | None = None
    reference_s3_keys: list[str] = Field(min_length=1, max_length=6)
    voice_id: str | None = None


class AddShotRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=2000)
    camera_notes: str | None = Field(default=None, max_length=500)
    duration_seconds: int = Field(default=5, ge=3, le=15)
    character_ids: list[str] = Field(default_factory=list, max_length=4)
    model_id: str | None = None


class ApprovePlanRequest(BaseModel):
    # Lets the frontend's plan-review screen submit a user-edited plan
    # (spec §53). If omitted, the plan already stored from POST /plan is
    # used unchanged.
    plan: ProductionPlan | None = None


def _project_dict(project) -> dict:
    return {
        "id": project.id, "title": project.title, "description": project.description, "status": project.status,
        "aspect_ratio": project.aspect_ratio, "resolution": project.resolution,
        "output_url": presign_download(project.output_s3_key) if project.output_s3_key else None,
        "error_message": public_project_error_message(project.error_message),
        "production_plan": (project.metadata_json or {}).get("production_plan"),
        "editor_timeline": (project.metadata_json or {}).get("editor_timeline"),
        "preview_started": bool((project.metadata_json or {}).get("preview_started", False)),
        "current_production_id": project.current_production_id,
        # 0028: archived projects are hidden from the active library and are
        # reachable through the archive view only.
        "archived_at": project.archived_at.isoformat() if project.archived_at else None,
        # 0017: which editor revision this project's current master rendered.
        "rendered_revision": project.rendered_revision,
        "rendered_render_job_id": project.rendered_render_job_id,
        "timeline_revision": stored_revision((project.metadata_json or {}).get("editor_timeline")),
    }


def _shot_dict(shot, *, preview: dict[str, Any] | None = None) -> dict:
    payload = {
        "id": shot.id, "order_index": shot.order_index, "scene_number": shot.scene_number, "status": shot.status, "prompt": shot.prompt,
        "camera_notes": shot.camera_notes, "duration_seconds": shot.duration_seconds,
        "character_ids": shot.character_ids, "generation_id": shot.generation_id,
        "generation_history": shot.generation_history,  # V2 (B08): past generation_ids, oldest first
        "reference_shot_id": shot.reference_shot_id,
        "product_id": shot.product_id,
        "continuity_mode": shot.continuity_mode,
        "timeline_duration_seconds": float(shot.timeline_duration_seconds) if shot.timeline_duration_seconds is not None else None,
        # Playback fields are only populated for a completed, owned version
        # (see services/editor/snapshot.py::generation_preview).
        "preview_url": None,
        "thumbnail_url": None,
        "preview_generation_id": None,
        "preview_expires_at": None,
    }
    if preview:
        payload.update(preview)
    return payload


async def _preview_for_shot(session: AsyncSession, shot, user_id: str) -> dict[str, Any] | None:
    if not shot.generation_id:
        return None
    generation = await session.get(Generation, shot.generation_id)
    return snapshot.generation_preview(generation, user_id)


async def _shot_payload(session: AsyncSession, shot, user_id: str) -> dict:
    return _shot_dict(shot, preview=await _preview_for_shot(session, shot, user_id))


async def _shot_payloads(session: AsyncSession, shots, user_id: str) -> list[dict]:
    generations = await snapshot.load_generations(
        session, [shot.generation_id for shot in shots if shot.generation_id]
    )
    return [
        _shot_dict(shot, preview=snapshot.generation_preview(generations.get(shot.generation_id), user_id))
        for shot in shots
    ]


def _character_dict(character) -> dict:
    return {
        "id": character.id, "name": character.name, "locked_version": character.locked_version,
        "reference_urls": [presign_download(k) for k in character.reference_s3_keys],
        "voice_id": character.voice_id,
    }


async def _get_owned_or_404(session: AsyncSession, project_id: str, user_id: str):
    project = await MovieService(session).repo.get_owned(project_id, user_id)
    if not project:
        raise ProjectNotFoundError("Project not found", details={"project_id": project_id})
    return project


@router.post("")
async def create_project(
    body: CreateProjectRequest,
    idempotency_key: str = Header(..., alias="Idempotency-Key", min_length=1, max_length=128),
    user_id: str = Depends(current_user_id),
    session: AsyncSession = Depends(db_session),
):
    project = await MovieService(session).create_project(
        user_id,
        body.title,
        body.description,
        body.aspect_ratio,
        body.resolution,
        idempotency_key=idempotency_key,
    )
    return _project_dict(project)


@router.patch("/{project_id}")
async def update_project(
    project_id: str, body: UpdateProjectRequest,
    user_id: str = Depends(current_user_id), session: AsyncSession = Depends(db_session),
):
    """Rename a project and/or change its description.

    gap-closure: a project could only be named once, at creation — a typo or an
    "Untitled project" was permanent from the UI. Only the fields the caller
    sends are written, so renaming cannot silently clear the description.
    """
    fields = body.model_dump(exclude_unset=True)
    if not fields:
        raise HTTPException(status_code=400, detail="Send a title, a description, or both")

    project = await _get_owned_or_404(session, project_id, user_id)

    if "title" in fields:
        title = (fields["title"] or "").strip()
        if not title:
            raise HTTPException(status_code=422, detail="title cannot be blank")
        project.title = title
    if "description" in fields:
        description = fields["description"]
        project.description = (description or "").strip() or None

    await session.commit()
    # `set_config(..., true)` is transaction-local, and this refresh opens a new
    # transaction: without re-applying the owner context the row-level security
    # policy hides the row and refresh raises (production 500 on every rename).
    await session.execute(
        text("SELECT set_config('app.current_user_id', :uid, true)"), {"uid": user_id}
    )
    await session.refresh(project)
    return _project_dict(project)


@router.post("/{project_id}/characters")
async def create_character(project_id: str, body: CreateCharacterRequest, user_id: str = Depends(current_user_id), session: AsyncSession = Depends(db_session)):
    await _get_owned_or_404(session, project_id, user_id)
    from app.services.storage.upload_records import require_validated_direct_uploads
    await require_validated_direct_uploads(
        session, user_id=user_id, keys=body.reference_s3_keys, attach=True, project_id=project_id,
    )
    character = await MovieService(session).create_character(user_id, project_id, body.name, body.description, body.reference_s3_keys, body.voice_id)
    return _character_dict(character)


@router.post("/{project_id}/shots")
async def add_shot(project_id: str, body: AddShotRequest, user_id: str = Depends(current_user_id), session: AsyncSession = Depends(db_session)):
    shot = await MovieService(session).add_shot(
        user_id, project_id, prompt=body.prompt, camera_notes=body.camera_notes,
        duration_seconds=body.duration_seconds, character_ids=body.character_ids, model_id=body.model_id,
    )
    return await _shot_payload(session, shot, user_id)


class EditorTimelineRequest(BaseModel):
    timeline: dict[str, Any]
    # Server-owned revision the caller last saw. Required once a project stores
    # a v2 document; omitted legacy saves are only accepted while the stored
    # document is missing or still v1.
    base_revision: int | None = Field(default=None, ge=0)


def _timeline_error(path: str, message: str) -> EditorTimelineInvalid:
    return EditorTimelineInvalid(
        "The editor timeline is invalid",
        details={"errors": [{"path": path, "message": message}]},
    )


async def _owned_brand_kit(
    session: AsyncSession, user_id: str, kit_id: str, cache: dict[str, BrandKit | None]
) -> BrandKit | None:
    if kit_id not in cache:
        kit = await session.get(BrandKit, kit_id)
        cache[kit_id] = kit if kit is not None and kit.user_id == user_id else None
    return cache[kit_id]


async def _owned_project_asset(
    session: AsyncSession, project_id: str, user_id: str, asset_id: str,
    cache: dict[str, Asset | None],
) -> Asset | None:
    if asset_id not in cache:
        asset = await session.get(Asset, asset_id)
        cache[asset_id] = (
            asset
            if asset is not None and asset.project_id == project_id and asset.user_id == user_id
            else None
        )
    return cache[asset_id]


def _brandkit_key(kit: BrandKit, slot: str) -> str | None:
    return {
        "logo": kit.logo_s3_key,
        "watermark": kit.watermark_s3_key,
        "music": kit.default_music_s3_key,
    }[slot]


async def _validate_editor_references(
    session: AsyncSession, user_id: str, project_id: str, timeline: dict[str, Any],
    owned_shots, *, allow_deprecated: bool = False,
) -> None:
    """Referential checks for a v2 document (plan section 4.1).

    Clients send IDs, never raw S3 keys. Every ID must resolve to something the
    caller can actually use: a shot in this project, a non-deprecated catalog
    entry (with the premium entitlement when required), a brand-kit slot they
    own, or an asset uploaded to this project.
    """
    manifest = load_manifest()
    premium = premium_assets_allowed(await get_user_entitlement(session, user_id))
    shot_map = {shot.id: shot for shot in owned_shots}
    brand_kits: dict[str, BrandKit | None] = {}
    project_assets: dict[str, Asset | None] = {}

    for index, clip in enumerate(timeline.get("clips", [])):
        shot = shot_map.get(clip["shotId"])
        if shot is None:
            raise _timeline_error(
                f"clips.{index}.shotId", "must reference a shot in this project"
            )
        generation_id = clip.get("generationId")
        if generation_id:
            versions = set(shot.generation_history or [])
            if shot.generation_id:
                versions.add(shot.generation_id)
            if generation_id not in versions:
                raise _timeline_error(
                    f"clips.{index}.generationId", "must be a version of this shot"
                )

    for index, layer in enumerate(timeline.get("audioLayers", [])):
        asset_id = layer.get("assetId")
        if not asset_id:
            continue
        path = f"audioLayers.{index}.assetId"
        try:
            reference = parse_asset_reference(asset_id)
        except AssetNotFoundError:
            raise _timeline_error(
                path, "must be a catalog, brand-kit, or project audio asset id"
            )
        if reference.kind == "catalog":
            try:
                asset = require_asset(
                    manifest, reference.asset_id,
                    premium_assets=premium, allow_deprecated=allow_deprecated,
                )
            except AssetNotFoundError as exc:
                raise _timeline_error(path, exc.message)
            if asset.render_kind != "audio" and "audio" not in asset.capabilities:
                raise _timeline_error(path, "must reference an audio asset")
        elif reference.kind == "brandkit":
            kit = await _owned_brand_kit(session, user_id, reference.brandkit_id, brand_kits)
            if kit is None or reference.slot != "music" or not kit.default_music_s3_key:
                raise _timeline_error(
                    path, "must reference a music track in your own brand kit"
                )
        else:
            asset = await _owned_project_asset(
                session, project_id, user_id, reference.asset_id, project_assets
            )
            if asset is None or asset.type != "audio":
                raise _timeline_error(
                    path, "must reference an audio asset uploaded to this project"
                )

    for index, layer in enumerate(timeline.get("assetLayers", [])):
        path = f"assetLayers.{index}.assetId"
        try:
            reference = parse_asset_reference(layer["assetId"])
        except AssetNotFoundError:
            raise _timeline_error(
                path, "must be a catalog, brand-kit, or project image asset id"
            )
        if reference.kind == "catalog":
            try:
                asset = require_asset(
                    manifest, reference.asset_id,
                    premium_assets=premium, allow_deprecated=allow_deprecated,
                )
            except AssetNotFoundError as exc:
                raise _timeline_error(path, exc.message)
            if asset.render_kind == "audio":
                raise _timeline_error(path, "must reference a visual asset")
        elif reference.kind == "brandkit":
            kit = await _owned_brand_kit(session, user_id, reference.brandkit_id, brand_kits)
            if (
                kit is None
                or reference.slot == "music"
                or not _brandkit_key(kit, reference.slot)
            ):
                raise _timeline_error(
                    path, "must reference a logo or watermark in your own brand kit"
                )
        else:
            asset = await _owned_project_asset(
                session, project_id, user_id, reference.asset_id, project_assets
            )
            if asset is None or not (asset.mime_type or "").startswith("image/"):
                raise _timeline_error(
                    path, "must reference an image asset uploaded to this project"
                )


@router.put("/{project_id}/editor-timeline")
async def save_editor_timeline(
    project_id: str, body: EditorTimelineRequest,
    user_id: str = Depends(current_user_id), session: AsyncSession = Depends(db_session),
):
    """Persist user-owned editor state without changing generation or credit state.

    Revision rules (plan sections 4.2/4.3): `base_revision` must equal the
    stored revision while the project row is locked, so two concurrent saves
    cannot both win. Mismatch returns 409 with the current document and
    revision; nothing is written. Legacy v1 documents are accepted and stored
    as v2, and legacy callers that omit `base_revision` are only accepted while
    no v2 document exists yet.
    """
    project = (
        await session.execute(
            select(Project)
            .where(Project.id == project_id, Project.user_id == user_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if not project:
        raise ProjectNotFoundError("Project not found", details={"project_id": project_id})

    metadata = dict(project.metadata_json or {})
    stored = metadata.get("editor_timeline")
    stored_document = dict(stored) if isinstance(stored, dict) else None

    if (
        body.base_revision is None
        and isinstance(stored_document, dict)
        and stored_document.get("version") == 2
    ):
        raise EditorTimelineConflict(
            "Reload the latest timeline before saving.",
            details={
                "current_revision": stored_revision(stored_document),
                "current_timeline": stored_document,
                "required": "base_revision",
            },
        )

    base_revision = body.base_revision if body.base_revision is not None else 0
    save = prepare_timeline_save(
        body.timeline, base_revision=base_revision, stored=stored_document
    )

    owned_shots = await MovieService(session).repo.get_shots(project_id)
    await _validate_editor_references(session, user_id, project_id, save.timeline, owned_shots)

    # Keep scene-level script and sequence data aligned with the editor; clip
    # variants from one shot share one prompt and aggregate their duration.
    owned_shot_map = {shot.id: shot for shot in owned_shots}
    shot_prompts: dict[str, str] = {}
    shot_order: dict[str, int] = {}
    shot_durations: dict[str, float] = {}
    for index, clip in enumerate(save.timeline["clips"]):
        shot = owned_shot_map[clip["shotId"]]
        prompt = clip.get("prompt") or shot.prompt
        if shot.id in shot_prompts and shot_prompts[shot.id] != prompt:
            raise _timeline_error(
                f"clips.{index}.prompt",
                "clips derived from the same shot must share one generation prompt",
            )
        shot_prompts[shot.id] = prompt
        shot_order.setdefault(shot.id, len(shot_order))
        shot_durations[shot.id] = (
            shot_durations.get(shot.id, 0.0)
            + float(clip["duration"])
            - float(clip.get("trimStart", 0))
            - float(clip.get("trimEnd", 0))
        )

    metadata["editor_timeline"] = save.timeline
    project.metadata_json = metadata
    for shot_id, prompt in shot_prompts.items():
        shot = owned_shot_map[shot_id]
        shot.prompt = prompt
        shot.order_index = shot_order[shot_id]
        shot.timeline_duration_seconds = shot_durations[shot_id]
    next_order = len(shot_order)
    for shot in sorted(owned_shots, key=lambda item: item.order_index):
        if shot.id not in shot_order:
            shot.order_index = next_order
            next_order += 1

    await session.commit()
    return {
        "saved": True,
        "revision": save.revision,
        "editor_timeline": save.timeline,
        "rendered_revision": project.rendered_revision,
    }


@router.post("/{project_id}/shots/{shot_id}/submit")
async def submit_shot(
    project_id: str,
    shot_id: str,
    idempotency_key: str = Header(..., alias="Idempotency-Key", min_length=1, max_length=128),
    user_id: str = Depends(current_user_id),
    session: AsyncSession = Depends(db_session),
):
    shot = await MovieService(session).submit_shot(
        user_id, project_id, shot_id, idempotency_key=idempotency_key,
    )
    return await _shot_payload(session, shot, user_id)


class RegenerateShotRequest(BaseModel):
    prompt: str | None = Field(default=None, max_length=2000)


@router.post("/{project_id}/shots/{shot_id}/regenerate")
async def regenerate_shot(
    project_id: str,
    shot_id: str,
    body: RegenerateShotRequest,
    idempotency_key: str = Header(..., alias="Idempotency-Key", min_length=1, max_length=128),
    user_id: str = Depends(current_user_id),
    session: AsyncSession = Depends(db_session),
):
    """V2 (B08 — scene versioning): creates a new attempt at this shot,
    optionally with an edited prompt, without losing the previous one."""
    shot = await MovieService(session).regenerate_shot(
        user_id, project_id, shot_id, prompt=body.prompt,
        idempotency_key=idempotency_key,
    )
    return await _shot_payload(session, shot, user_id)


class SelectShotVersionRequest(BaseModel):
    generation_id: str


@router.post("/{project_id}/shots/{shot_id}/select-version")
async def select_shot_version(project_id: str, shot_id: str, body: SelectShotVersionRequest, user_id: str = Depends(current_user_id), session: AsyncSession = Depends(db_session)):
    shot = await MovieService(session).select_shot_version(project_id, shot_id, body.generation_id)
    return await _shot_payload(session, shot, user_id)


@router.get("/{project_id}/shots/{shot_id}/versions")
async def list_shot_versions(project_id: str, shot_id: str, user_id: str = Depends(current_user_id), session: AsyncSession = Depends(db_session)):
    """Every version of one shot, newest attempt first, with fresh preview URLs.

    Authorized through the project (owned by the caller) and the shot (must
    belong to that project); never an arbitrary generation id. Playback URLs
    are reissued here because the 900 s presigned TTL can expire mid-session.
    """
    await _get_owned_or_404(session, project_id, user_id)
    shot = await MovieService(session).repo.get_shot_owned(shot_id, project_id)
    if shot is None:
        raise ShotNotFoundError("Shot not found", details={"shot_id": shot_id})

    ordered_ids: list[str] = []
    for generation_id in [*(shot.generation_history or []), shot.generation_id]:
        if generation_id and generation_id not in ordered_ids:
            ordered_ids.append(generation_id)
    generations = await snapshot.load_generations(session, ordered_ids)
    versions = [
        snapshot.generation_version_dict(
            generations[generation_id],
            selected=generation_id == shot.generation_id,
            user_id=user_id,
        )
        for generation_id in reversed(ordered_ids)
        if generation_id in generations
    ]
    return {
        "shot_id": shot.id,
        "selected_generation_id": shot.generation_id,
        "versions": versions,
    }


@router.get("/{project_id}/shots/{shot_id}/estimate")
async def estimate_shot(project_id: str, shot_id: str, user_id: str = Depends(current_user_id), session: AsyncSession = Depends(db_session)):
    """Read-only credit estimate for regenerating one shot.

    Nothing is reserved and no Generation/RenderJob row is created: this is
    the number the confirmation dialog shows before the user explicitly pays
    (plan section 1.2). The charge itself still happens in the existing
    generation path, not here.
    """
    await _get_owned_or_404(session, project_id, user_id)
    shot = await MovieService(session).repo.get_shot_owned(shot_id, project_id)
    if shot is None:
        raise ShotNotFoundError("Shot not found", details={"shot_id": shot_id})

    default_models = movie_shot_models()
    model_id = shot.model_id or (default_models[0]["id"] if default_models else None)
    if model_id is None:
        raise InvalidGenerationParamsError("No movie-capable model is available")
    model = get_model(model_id)
    provider_cost, credits = estimate_reservation(
        model, duration_seconds=shot.duration_seconds
    )
    balance = await CreditService(session).balance(user_id)
    return {
        "shot_id": shot.id,
        "model_id": model_id,
        "duration_seconds": shot.duration_seconds,
        "credits": credits,
        "provider_cost_usd": round(provider_cost, 6),
        "balance": balance,
        "affordable": balance >= credits,
        "read_only": True,
        "basis": model.get(
            "cost_estimate_basis",
            "catalog provider-price snapshot; not provider-invoice-reconciled",
        ),
    }


@router.post("/{project_id}/plan")
async def create_plan(project_id: str, body: PlanRequest, user_id: str = Depends(current_user_id), session: AsyncSession = Depends(db_session)):
    """Synchronous Director call. Kept for callers that still want the plan in
    the same response; the UI uses `POST /{id}/plan-jobs` so a slow free model
    cannot block the storyboard screen.

    Spends no credits and creates no Shots — see `approve_plan` for that."""
    project = await _get_owned_or_404(session, project_id, user_id)
    production = await run_plan(session, user_id=user_id, project=project, request=body)
    return {**_project_dict(project), "production_id": production.id}


@router.post("/{project_id}/plan-jobs", status_code=202)
async def start_plan_job(project_id: str, body: PlanRequest, user_id: str = Depends(current_user_id), session: AsyncSession = Depends(db_session)):
    """Queue the Director in the ARQ worker and return immediately.

    202 with the durable job row, never a plan: the client polls
    `GET /{id}/plan-jobs/{job_id}` (or `GET /{id}`, which carries the latest
    job) until it reports `succeeded` or `failed`. Re-POSTing while a job for
    this project is still queued/running returns that same job
    (`idempotent: true`) instead of starting — and paying for — a second
    Director call."""
    project = await _get_owned_or_404(session, project_id, user_id)
    job, created = await start_planning_job(
        session, user_id=user_id, project=project, request=body
    )
    return {**planning_job_dict(job), "idempotent": not created}


@router.get("/{project_id}/plan-jobs/{job_id}")
async def get_plan_job(project_id: str, job_id: str, user_id: str = Depends(current_user_id), session: AsyncSession = Depends(db_session)):
    """Status for one planning job. `status` is the lifecycle
    (queued -> running -> succeeded|failed); on failure `error` carries the
    same per-scene reasons approval would have raised."""
    await _get_owned_or_404(session, project_id, user_id)
    job = await load_planning_job(session, project_id=project_id, job_id=job_id)
    if job is None:
        raise PlanningJobNotFoundError("Planning job not found", details={"job_id": job_id})
    return planning_job_dict(job)


@router.post("/{project_id}/plan-jobs/{job_id}/retry", status_code=202)
async def retry_plan_job(project_id: str, job_id: str, user_id: str = Depends(current_user_id), session: AsyncSession = Depends(db_session)):
    """Re-run a failed planning job with the request it already stored.

    Retrying from the row (not from client-supplied text) is deliberate: the
    user's prompt and delivery settings are exactly what they submitted, and a
    stale browser tab cannot silently re-plan a different brief. Still goes
    through `start_planning_job`, so a retry while another job is in flight
    reuses that job instead of stacking a second Director call."""
    project = await _get_owned_or_404(session, project_id, user_id)
    previous = await load_planning_job(session, project_id=project_id, job_id=job_id)
    if previous is None:
        raise PlanningJobNotFoundError("Planning job not found", details={"job_id": job_id})
    if previous.status != PlanningJobStatus.FAILED:
        raise HTTPException(
            status_code=409,
            detail="Only a failed planning job can be retried",
        )
    request = PlanRequest.model_validate(previous.request_json or {})
    job, created = await start_planning_job(
        session, user_id=user_id, project=project, request=request
    )
    return {**planning_job_dict(job), "idempotent": not created}


@router.post("/{project_id}/approve-plan")
async def approve_plan(project_id: str, body: ApprovePlanRequest, user_id: str = Depends(current_user_id), session: AsyncSession = Depends(db_session)):
    """Turns the (optionally user-edited) plan into real Shot rows AND
    the real DAG (orchestration/dag.py) — SCENE/VOICE/CAPTIONS/MUSIC/
    BRANDING/RENDER tasks with real dependency edges. Still spends no
    credits and enqueues nothing — see `generate_project` for that step.

    gap-closure: previously nothing validated the plan between "Director
    produced it" and "user can approve it" — a plan referencing a
    nonexistent character/brand_kit, or one that was mostly
    stock_video/text_graphic scenes (silently skipped by the executor),
    was approvable with no warning. See orchestration/plan_validator.py."""
    project = await _get_owned_or_404(session, project_id, user_id)
    if body.plan is not None:
        plan = body.plan
    else:
        _production, plan = await executor.load_plan_for_project(session, project)
        if plan is None:
            from app.core.exceptions import InvalidGenerationParamsError
            raise InvalidGenerationParamsError("No plan to approve — call POST /plan first, or include one in this request")
        plan = normalize_plan_for_render(plan)

    validation_errors = await validate_plan(session, user_id, project_id, plan)
    if validation_errors:
        raise PlanValidationError("This plan cannot be approved as-is", details={"errors": validation_errors})

    metadata = dict(project.metadata_json or {})
    metadata["preview_started"] = False
    project.metadata_json = metadata
    result = await executor.execute_plan(session, user_id, project, plan)
    return {
        **_project_dict(project),
        "production_id": result.production_id,
        "shots": await _shot_payloads(session, result.created_shots, user_id),
        "skipped_scenes": result.skipped_scenes,
        "warnings": result.warnings,
    }


@router.post("/{project_id}/generate")
async def generate_project(project_id: str, user_id: str = Depends(current_user_id), session: AsyncSession = Depends(db_session)):
    """The credit-spending step. gap-closure (0007): this is now
    literally "Production approved -> DAG initialized -> find root
    tasks -> enqueue READY roots" — reserves the ProductionBudget (the
    real per-generation reservation still happens inside
    GenerationService.create when each SCENE task's job actually
    submits — this is the production-level checkpoint on top of that,
    see services/production/budget_service.py) and calls
    orchestration/scheduler.py::start_production, which is the ONLY
    place a task is ever enqueued without having been triggered by
    another task's completion.

    Previously (rounds 1-2) this endpoint synchronously submitted every
    pending shot itself via asyncio.gather — that direct-submission code
    path is gone; SCENE tasks are submitted by jobs/production.py's
    run_scene_task, dispatched by the scheduler, not by this endpoint.

    Safe to call more than once — start_production only enqueues tasks
    still in `ready` status; a production already running has none."""
    project = await _get_owned_or_404(session, project_id, user_id)
    if not project.current_production_id:
        from app.core.exceptions import InvalidGenerationParamsError
        raise InvalidGenerationParamsError("This project has no approved plan yet — call POST /approve-plan first")

    production = await session.get(Production, project.current_production_id)
    if ProductionStatus(production.status) not in (ProductionStatus.APPROVED, ProductionStatus.QUEUED):
        from app.core.exceptions import InvalidGenerationParamsError
        raise InvalidGenerationParamsError(
            f"This production is '{production.status}', not approved — nothing to generate",
            details={"production_id": production.id, "status": production.status},
        )

    from app.services.entitlements import enforce_production_concurrency
    await enforce_production_concurrency(session, user_id, production.id)
    await ProductionBudgetService(session).reserve(production.id)

    production.status = ProductionStatus.RUNNING
    production.execution_status = ProductionStatus.RUNNING
    production.started_at = datetime.now(timezone.utc)
    await session.commit()

    enqueued = await start_production(session, production.id)
    metadata = dict(project.metadata_json or {})
    metadata["preview_started"] = True
    project.metadata_json = metadata
    await session.commit()
    return {**_project_dict(project), "production_id": production.id, "tasks_enqueued": enqueued}


@router.get("/{project_id}/characters")
async def list_characters(project_id: str, user_id: str = Depends(current_user_id), session: AsyncSession = Depends(db_session)):
    await _get_owned_or_404(session, project_id, user_id)  # ownership check before listing
    characters = await MovieService(session).repo.list_characters(project_id)
    return {"characters": [_character_dict(c) for c in characters]}


class ProjectAssetRequest(BaseModel):
    key: str = Field(min_length=1, max_length=1024)
    file_name: str = Field(min_length=1, max_length=255)
    mime_type: str = Field(min_length=1, max_length=120)
    duration_seconds: float | None = Field(default=None, gt=0, le=3600)
    # `audio` keeps the original contract (music beds). `image` adds editor
    # overlay assets (plan Phase 5/6) on the same upload/registration path.
    kind: Literal["audio", "image"] = "audio"


# Animated GIF is deliberately excluded: the renderer draws one still frame,
# so accepting it would promise motion the export cannot deliver.
EDITOR_IMAGE_MIME_TYPES = ("image/png", "image/jpeg", "image/webp")


async def _measure_uploaded_duration(key: str) -> float | None:
    """Server-side duration probe for an uploaded audio asset.

    The endpoint never trusts the client's duration when the file can be
    measured. A missing ffprobe or an unreadable container falls back to the
    caller's declared duration; if neither exists the save is rejected.
    """
    from app.services.media.ffmpeg import FfmpegError, probe_duration_seconds

    suffix = (Path(key).suffix or ".bin")[:10]
    try:
        with tempfile.TemporaryDirectory(prefix="vivid-asset-") as tmpdir:
            local_path = str(Path(tmpdir) / f"asset{suffix}")
            download_to_path(key, local_path)
            return await probe_duration_seconds(local_path)
    except VividGenError:
        raise
    except (FfmpegError, OSError):
        return None
    except Exception:  # noqa: BLE001 - boto3/botocore errors vary by transport
        return None


@router.get("/{project_id}/assets")
async def list_project_assets(
    project_id: str,
    kind: Literal["audio", "image"] = "audio",
    user_id: str = Depends(current_user_id), session: AsyncSession = Depends(db_session),
):
    """Uploaded assets for this project: music beds (`audio`, default) or
    image overlays (`image`).

    Only rows created through the endpoint below are listed; generated
    voice/music assets are not user-uploadable beds, and render outputs are not
    uploads.
    """
    await _get_owned_or_404(session, project_id, user_id)
    rows = (
        await session.execute(
            select(Asset)
            .where(
                Asset.project_id == project_id,
                Asset.user_id == user_id,
                Asset.type == kind,
                Asset.source == "upload",
            )
            .order_by(Asset.created_at.desc())
        )
    ).scalars().all()
    return {"assets": [snapshot.project_asset_dict(asset) for asset in rows], "kind": kind}


async def _find_project_asset(
    session: AsyncSession, project_id: str, user_id: str, key: str, *, asset_type: str,
) -> Asset | None:
    return (
        await session.execute(
            select(Asset).where(
                Asset.project_id == project_id,
                Asset.user_id == user_id,
                Asset.s3_key == key,
                Asset.type == asset_type,
            )
        )
    ).scalar_one_or_none()


@router.post("/{project_id}/assets", status_code=201)
async def create_project_asset(
    project_id: str, body: ProjectAssetRequest,
    user_id: str = Depends(current_user_id), session: AsyncSession = Depends(db_session),
):
    """Register a direct-to-S3 upload as a project asset.

    Enforces the caller's own `uploads/{uid}/` prefix, a MIME allowlist per
    kind (`audio` music beds, `image` editor overlays), a real `head_object`,
    a size ceiling, and — for audio — a server-side duration probe. Repeating
    the same key is idempotent, so a retried request cannot create two rows for
    one file.

    Two concurrent requests can both miss the pre-insert lookup. The insert
    therefore relies on a partial unique index per asset type
    (`uq_asset_project_audio_key` from migration 0018,
    `uq_asset_project_image_key` from migration 0019) with `ON CONFLICT DO
    NOTHING` and re-reads the winning row, so the loser returns the same asset
    instead of a 500 or a duplicate.
    """
    await _get_owned_or_404(session, project_id, user_id)
    from app.services.storage.upload_records import require_validated_direct_uploads
    await require_validated_direct_uploads(session, user_id=user_id, keys=[body.key])
    prefix = f"{settings.s3_input_prefix}/{user_id}/"
    if not body.key.startswith(prefix) or ".." in body.key.split("/"):
        raise ForbiddenError(
            "Uploaded keys must live under your own upload prefix",
            details={"key": body.key},
        )
    if body.kind == "audio":
        if not body.mime_type.startswith("audio/") or body.mime_type not in settings.allowed_upload_content_types:
            raise UnsupportedUploadTypeError(
                f"content_type '{body.mime_type}' is not accepted for project audio",
                details={"content_type": body.mime_type, "allowed": settings.allowed_upload_content_types},
            )
    elif body.mime_type not in EDITOR_IMAGE_MIME_TYPES:
        raise UnsupportedUploadTypeError(
            f"content_type '{body.mime_type}' is not accepted for editor images",
            details={"content_type": body.mime_type, "allowed": list(EDITOR_IMAGE_MIME_TYPES)},
        )

    tracked_upload = (await session.execute(
        select(TemporaryUpload)
        .where(TemporaryUpload.object_key == body.key, TemporaryUpload.user_id == user_id)
        .with_for_update()
    )).scalar_one_or_none()
    if (
        not tracked_upload
        or tracked_upload.status not in {"validated", "attached"}
        or (tracked_upload.status == "validated" and tracked_upload.expires_at <= datetime.now(timezone.utc))
    ):
        raise InvalidGenerationParamsError(
            "Verify this upload before adding it to a project. Re-upload the file if verification expired.",
            details={"upload_status": tracked_upload.status if tracked_upload else "untracked"},
        )
    if tracked_upload.verified_content_type != body.mime_type:
        raise InvalidGenerationParamsError(
            "The uploaded file type does not match this project asset.",
            details={"verified_content_type": tracked_upload.verified_content_type},
        )
    if tracked_upload.attached_project_id and tracked_upload.attached_project_id != project_id:
        raise ForbiddenError("This upload is already attached to another project")

    existing = await _find_project_asset(session, project_id, user_id, body.key, asset_type=body.kind)
    if existing is not None:
        await register_stored_file(
            session,
            user_id=user_id,
            project_id=project_id,
            storage_key=body.key,
            category="upload",
            source_record_type="asset",
            source_record_id=existing.id,
            content_type=tracked_upload.verified_content_type,
            size_bytes=tracked_upload.actual_size_bytes,
            metadata={"purpose": "project_asset"},
        )
        await session.commit()
        return {"asset": snapshot.project_asset_dict(existing), "idempotent": True}

    if not object_exists(body.key):
        raise AssetNotFoundError(
            "Uploaded object was not found in storage",
            details={"key": body.key},
        )
    size = object_size(body.key)
    if size is None or size != tracked_upload.actual_size_bytes:
        raise InvalidGenerationParamsError(
            "The upload size could not be verified. Verify the file again before attaching it.",
            details={"upload_status": tracked_upload.status},
        )
    limit = settings.max_upload_bytes if body.kind == "audio" else settings.editor_image_max_bytes
    if size is not None and size > limit:
        raise DownloadTooLargeError(
            f"This file is too large to use ({size} bytes, limit is {limit})",
            details={"key": body.key, "size": size, "limit": limit},
        )

    duration: float | None = None
    if body.kind == "audio":
        duration = await _measure_uploaded_duration(body.key)
        if duration is None:
            duration = body.duration_seconds
        if duration is None:
            raise InvalidGenerationParamsError(
                "Could not determine this audio file's duration; send duration_seconds",
                details={"key": body.key},
            )

    asset_id = "asset_" + uuid4().hex
    result = await session.execute(
        pg_insert(Asset)
        .values(
            id=asset_id,
            project_id=project_id,
            user_id=user_id,
            type=body.kind,
            source="upload",
            s3_key=body.key,
            mime_type=body.mime_type,
            duration_seconds=duration,
            asset_metadata={"file_name": body.file_name},
        )
        .on_conflict_do_nothing(
            index_elements=["project_id", "user_id", "s3_key"],
            index_where=text(f"type = '{body.kind}'"),
        )
    )
    inserted = (result.rowcount or 0) == 1
    asset = await _find_project_asset(session, project_id, user_id, body.key, asset_type=body.kind)
    if asset is None:
        raise HTTPException(status_code=409, detail="The upload could not be registered")
    await register_stored_file(
        session,
        user_id=user_id,
        project_id=project_id,
        storage_key=body.key,
        category="upload",
        source_record_type="asset",
        source_record_id=asset.id,
        content_type=body.mime_type,
        size_bytes=size,
        metadata={"purpose": "project_asset"},
    )
    tracked_upload.status = "attached"
    tracked_upload.attached_project_id = project_id
    tracked_upload.attached_at = tracked_upload.attached_at or datetime.now(timezone.utc)
    await session.commit()

    payload = {"asset": snapshot.project_asset_dict(asset)}
    if not inserted:
        payload["idempotent"] = True
    return payload


@router.get("/{project_id}")
async def get_project(project_id: str, user_id: str = Depends(current_user_id), session: AsyncSession = Depends(db_session)):
    repo_service = MovieService(session)
    project = await _get_owned_or_404(session, project_id, user_id)
    shots = await repo_service.repo.get_shots(project_id)
    characters = await repo_service.repo.list_characters(project_id)
    latest_master = await snapshot.latest_render_job(session, project_id, purpose="master")
    payload = {
        **_project_dict(project),
        "shots": await _shot_payloads(session, shots, user_id),
        "characters": [_character_dict(c) for c in characters],
        # Editor read-model (plan section 4.2): which clip versions the last
        # master actually rendered, whether Edit can unlock, and whether a
        # real caption asset exists to toggle.
        "latest_render": snapshot.render_job_dict(latest_master) if latest_master else None,
        "edit_unlocked": snapshot.edit_unlocked(shots),
        "captions_available": await snapshot.captions_available(session, project_id, user_id),
        "asset_catalog_version": snapshot.asset_catalog_version(),
    }
    _production, plan = await executor.load_plan_for_project(session, project)
    if plan is not None:
        # Never hand the storyboard UI a plan the executor cannot render. Plans
        # created before plan_normalizer.py existed (or by a model that ignored
        # the narrowed schema) are repaired on read; the operation is
        # idempotent, so an already-valid plan is returned unchanged.
        payload["production_plan"] = normalize_plan_for_render(plan).model_dump(mode="json")
    job = await latest_planning_job(session, project_id)
    payload["planning_job"] = planning_job_dict(job) if job else None
    return payload


@router.get("")
async def list_projects(
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    q: str | None = Query(default=None, min_length=1, max_length=200),
    status: ProjectStatus | None = Query(default=None),
    archived: bool = Query(default=False),
    user_id: str = Depends(current_user_id),
    session: AsyncSession = Depends(db_session),
    cursor: Annotated[str | None, Query(min_length=1, max_length=512)] = None,
):
    from app.services.movie.project_cursor import decode_project_cursor, encode_project_cursor

    if cursor and offset:
        raise InvalidGenerationParamsError("Project cursor and offset cannot be combined")
    seek = decode_project_cursor(
        cursor, user_id=user_id, query=q, status=status.value if status else None,
        archived=archived,
    ) if cursor else None
    projects = await MovieService(session).repo.list_for_user(
        user_id,
        limit=limit + 1,
        offset=offset,
        query=q,
        status=status.value if status else None,
        cursor=seek,
        archived=archived,
    )
    has_more = len(projects) > limit
    page = projects[:limit]
    return {
        "projects": [_project_dict(p) for p in page],
        "limit": limit,
        "offset": offset,
        "archived": archived,
        "has_more": has_more,
        "next_cursor": encode_project_cursor(
            user_id=user_id, created_at=page[-1].created_at, project_id=page[-1].id,
            query=q, status=status.value if status else None, archived=archived,
        ) if has_more and page else None,
    }


@router.post("/{project_id}/archive")
async def archive_project(
    project_id: str,
    user_id: str = Depends(current_user_id),
    session: AsyncSession = Depends(db_session),
):
    """Hide a project from the active library without losing its state."""
    from app.services.movie.service import archive_project as archive_project_service

    project = await archive_project_service(session, user_id=user_id, project_id=project_id)
    return _project_dict(project)


@router.post("/{project_id}/unarchive")
async def unarchive_project(
    project_id: str,
    user_id: str = Depends(current_user_id),
    session: AsyncSession = Depends(db_session),
):
    """Restore an archived project; refuses a second active project (PD-77)."""
    from app.services.movie.service import unarchive_project as unarchive_project_service

    project = await unarchive_project_service(session, user_id=user_id, project_id=project_id)
    return _project_dict(project)


@router.post("/{project_id}/cancel")
async def cancel_project(project_id: str, user_id: str = Depends(current_user_id), session: AsyncSession = Depends(db_session)):
    """gap-closure: previously there was no way to cancel an in-flight
    project anywhere in the API — see MovieService.cancel_project."""
    project = await MovieService(session).cancel_project(user_id, project_id)
    return _project_dict(project)


class RenderEditorRequest(BaseModel):
    # Phase 1 only queues masters. Preview renders have their own endpoint and
    # must never promote `project.output_s3_key` (services/editor/render_state.py).
    purpose: Literal["master"] = "master"


def _locked_clip_shot_ids(timeline: dict[str, Any], shots) -> list[str]:
    shot_map = {shot.id: shot for shot in shots}
    locked: list[str] = []
    for clip in timeline.get("clips", []):
        shot_id = clip.get("shotId") if isinstance(clip, dict) else None
        shot = shot_map.get(shot_id)
        if (shot is None or shot.status != "completed") and shot_id and shot_id not in locked:
            locked.append(shot_id)
    return locked


def _render_asset_error(exc: VividGenError, reason: str) -> EditorRenderBlocked:
    return EditorRenderBlocked(
        exc.message,
        details={"reason": reason, **exc.details},
    )


@router.post("/{project_id}/render-editor", status_code=202)
async def render_editor_timeline(
    project_id: str, body: RenderEditorRequest | None = None,
    user_id: str = Depends(current_user_id), session: AsyncSession = Depends(db_session),
):
    """Re-run only the final render from an already-generated production.

    No generation task is reset and no generation credits are reserved. The
    latest production must already have all non-render tasks completed/skipped.
    The render snapshots the timeline revision and shot versions in Phase 2.
    """
    from app.core.exceptions import ExportPricingUnavailable

    raise ExportPricingUnavailable(
        "Full-quality exports are temporarily unavailable until Vivid can show a price for your settings and get your approval."
    )

    result = await session.execute(
        select(Project).where(Project.id == project_id, Project.user_id == user_id).with_for_update()
    )
    project = result.scalar_one_or_none()
    if not project:
        raise ProjectNotFoundError("Project not found", details={"project_id": project_id})
    if not project.current_production_id:
        raise HTTPException(status_code=409, detail="Generate the project before rendering editor changes")
    production = await session.get(Production, project.current_production_id)
    if not production or production.project_id != project.id or production.user_id != user_id:
        raise HTTPException(status_code=409, detail="No owned production is available to render")
    tasks = await dag.list_tasks_for_production(session, production.id)
    render_task = next((task for task in tasks if task.type == ProductionTaskType.RENDER), None)
    if not render_task:
        raise HTTPException(status_code=409, detail="This production has no render task")
    unfinished = [task for task in tasks if task.type != ProductionTaskType.RENDER and not ProductionTaskStatus(task.status).is_satisfied]
    if unfinished:
        raise EditorRenderBlocked(
            "Wait for generation and production tasks to finish before rendering edits",
            details={"reason": "unfinished_tasks", "task_ids": [task.id for task in unfinished]},
        )
    if render_task.status == ProductionTaskStatus.RUNNING:
        raise EditorRenderBlocked(
            "An editor render is already running",
            details={"reason": "render_running", "render_task_id": render_task.id},
        )
    timeline = (project.metadata_json or {}).get("editor_timeline")
    if not isinstance(timeline, dict) or not isinstance(timeline.get("clips"), list):
        raise EditorTimelineInvalid("Save an editor timeline before rendering")
    if not timeline["clips"]:
        raise EditorTimelineInvalid("Add at least one clip to the timeline before rendering")

    shots = await MovieService(session).repo.get_shots(project_id)
    locked = _locked_clip_shot_ids(timeline, shots)
    if locked:
        raise EditorTimelineInvalid(
            "Some clips have no completed version yet",
            details={"errors": [{"path": "clips", "message": "clips must reference completed shots"}], "locked_shot_ids": locked},
        )
    try:
        await _validate_editor_references(
            session, user_id, project_id, timeline, shots, allow_deprecated=True
        )
    except AssetEntitlementRequired as exc:
        raise _render_asset_error(exc, "asset_entitlement_required")
    except AssetNotFoundError as exc:
        raise _render_asset_error(exc, "asset_unavailable")

    render_task.status = ProductionTaskStatus.READY
    render_task.error = None
    render_task.output_json = None
    render_task.render_job_id = None
    render_task.started_at = None
    render_task.completed_at = None
    production.status = ProductionStatus.RUNNING
    production.execution_status = ProductionStatus.RUNNING
    production.error = None
    production.completed_at = None
    project.status = ProjectStatus.ASSEMBLING
    await session.commit()
    enqueued = await scheduler.start_production(session, production.id)
    if enqueued < 1:
        raise HTTPException(status_code=503, detail="The editor render could not be queued")
    return {
        "queued": True,
        "production_id": production.id,
        "render_job_id": render_task.render_job_id,
        "purpose": (body or RenderEditorRequest()).purpose,
        "message": "Editor render queued",
    }


@router.post("/{project_id}/preview-render", status_code=202)
async def create_preview_render(
    project_id: str, user_id: str = Depends(current_user_id), session: AsyncSession = Depends(db_session),
):
    """Queue an approximate preview render (capped 30 s / 420p).

    Performs every real check now — ownership, timeline presence, single-flight
    preview, a completed production, locked clips, and premium-asset
    entitlement — then creates a `render_purpose="preview"` RenderJob and
    enqueues `jobs/preview.py::run_preview_render`.

    It never reserves credits, never calls the budget service, and never touches
    project status, the master pointer, or master assets. The project row is
    locked while the single-flight check runs so two concurrent requests cannot
    both queue a preview.
    """
    result = await session.execute(
        select(Project).where(Project.id == project_id, Project.user_id == user_id).with_for_update()
    )
    project = result.scalar_one_or_none()
    if not project:
        raise ProjectNotFoundError("Project not found", details={"project_id": project_id})

    timeline = (project.metadata_json or {}).get("editor_timeline")
    if not isinstance(timeline, dict) or not isinstance(timeline.get("clips"), list) or not timeline["clips"]:
        raise EditorRenderBlocked(
            "Add at least one clip to the timeline before previewing",
            details={"reason": "no_clips"},
        )
    active = await snapshot.latest_active_preview(session, project_id)
    if active is not None:
        raise PreviewRenderConflict(
            "A preview render is already running for this project",
            details={"render_job_id": active.id, "status": active.status},
        )

    entitlement = await get_user_entitlement(session, user_id)
    if entitlement["plan_key"] == "free":
        completed_preview_id = (await session.execute(
            select(RenderJob.id).where(
                RenderJob.project_id == project_id,
                RenderJob.user_id == user_id,
                RenderJob.render_purpose == "preview",
                RenderJob.status == RenderJobStatus.COMPLETED,
            ).limit(1)
        )).scalar_one_or_none()
        if completed_preview_id:
            raise EditorRenderBlocked(
                "This free project has already used its one completed preview. You can still edit the timeline and access existing work.",
                details={"reason": "preview_allowance_used", "render_job_id": completed_preview_id},
            )

    if not project.current_production_id:
        raise EditorRenderBlocked(
            "Generate the project before previewing edits",
            details={"reason": "no_production"},
        )
    production = await session.get(Production, project.current_production_id)
    if not production or production.project_id != project.id or production.user_id != user_id:
        raise EditorRenderBlocked(
            "No owned production is available to preview",
            details={"reason": "no_production"},
        )
    tasks = await dag.list_tasks_for_production(session, production.id)
    unfinished = [
        task for task in tasks
        if task.type != ProductionTaskType.RENDER
        and not ProductionTaskStatus(task.status).is_satisfied
    ]
    if unfinished:
        raise EditorRenderBlocked(
            "Wait for generation and production tasks to finish before previewing",
            details={"reason": "unfinished_tasks", "task_ids": [task.id for task in unfinished]},
        )

    shots = await MovieService(session).repo.get_shots(project_id)
    locked = _locked_clip_shot_ids(timeline, shots)
    if locked:
        raise EditorRenderBlocked(
            "Some clips have no completed version yet",
            details={"reason": "locked_clips", "locked_shot_ids": locked},
        )
    try:
        await _validate_editor_references(
            session, user_id, project_id, timeline, shots, allow_deprecated=True
        )
    except AssetEntitlementRequired as exc:
        raise _render_asset_error(exc, "asset_entitlement_required")
    except AssetNotFoundError as exc:
        raise _render_asset_error(exc, "asset_unavailable")

    render_job = RenderJob(
        id="rjob_" + uuid4().hex,
        project_id=project.id,
        production_id=production.id,
        user_id=user_id,
        status=RenderJobStatus.QUEUED,
        current_step="queued",
        attempt=1,
        render_purpose="preview",
        timeline_revision=snapshot.timeline_revision(project),
        shot_versions_json=snapshot.shot_versions(shots),
        catalog_version=snapshot.asset_catalog_version(),
    )
    session.add(render_job)
    await session.commit()

    try:
        await enqueue_preview_render(render_job.id)
    except Exception as exc:  # enqueue transport errors are service-unavailable
        failed = await session.get(RenderJob, render_job.id)
        if failed is not None:
            failed.status = RenderJobStatus.FAILED
            failed.current_step = "failed"
            failed.error = str(exc)[:500]
            failed.completed_at = datetime.now(timezone.utc)
            await session.commit()
        raise HTTPException(status_code=503, detail="The preview render could not be queued") from exc

    return {
        "render_job_id": render_job.id,
        "status": render_job.status,
        "purpose": "preview",
        "preview_max_seconds": settings.preview_render_max_seconds,
        "preview_resolution": settings.preview_render_resolution,
        "message": "Preview render queued",
    }


@router.get("/{project_id}/render-jobs/{job_id}")
async def get_render_job(project_id: str, job_id: str, user_id: str = Depends(current_user_id), session: AsyncSession = Depends(db_session)):
    """One render attempt with its snapshot and immutable output.

    Authorized through the project and the job's own user id; a job id from
    another project or user is a 404, never a cross-project read.
    """
    await _get_owned_or_404(session, project_id, user_id)
    job = (
        await session.execute(
            select(RenderJob).where(
                RenderJob.id == job_id,
                RenderJob.project_id == project_id,
                RenderJob.user_id == user_id,
            )
        )
    ).scalar_one_or_none()
    if job is None:
        raise RenderJobNotFoundError("Render job not found", details={"job_id": job_id})
    return snapshot.render_job_dict(job)


@router.get("/{project_id}/render-job")
async def get_latest_render_job(project_id: str, user_id: str = Depends(current_user_id), session: AsyncSession = Depends(db_session)):
    """gap-closure: previously the only render observability was
    Project.status (a 3-value string). Returns the most recent RenderJob
    for this project — created by jobs/production.py::run_render_task —
    so the frontend can show real step/attempt/error detail, not just
    'assembling'."""
    from sqlalchemy import select

    from app.models.render_job import RenderJob

    await _get_owned_or_404(session, project_id, user_id)
    row = (
        await session.execute(
            select(RenderJob).where(RenderJob.project_id == project_id).order_by(RenderJob.created_at.desc()).limit(1)
        )
    ).scalar_one_or_none()
    if not row:
        return {"render_job": None}
    return {"render_job": {
        "id": row.id, "status": row.status, "progress_percent": row.progress_percent,
        "current_step": row.current_step, "attempt": row.attempt, "error": public_workflow_error_message(row.error),
        "started_at": row.started_at, "completed_at": row.completed_at,
    }}


@router.get("/{project_id}/production-tasks")
async def get_production_tasks(project_id: str, user_id: str = Depends(current_user_id), session: AsyncSession = Depends(db_session)):
    """gap-closure (0007): real per-scene/per-step task list, now backed
    by an actual dependency graph (orchestration/dag.py) rather than
    round 2's flat list. Kept for backward compatibility with existing
    frontend code that already polls this path; GET /productions/{id}/dag
    (routers/productions.py) returns the same tasks PLUS the dependency
    edges, for the frontend's DAG visualization."""
    project = await _get_owned_or_404(session, project_id, user_id)
    if not project.current_production_id:
        return {"tasks": []}
    from app.orchestration import dag
    tasks = await dag.list_tasks_for_production(session, project.current_production_id)
    return {"tasks": [
        {
            "id": t.id, "type": t.type, "scene_number": t.scene_number, "status": t.status,
            "shot_id": t.shot_id, "render_job_id": t.render_job_id, "error": public_workflow_error_message(t.error),
            "started_at": t.started_at, "completed_at": t.completed_at,
        }
        for t in tasks
    ]}
