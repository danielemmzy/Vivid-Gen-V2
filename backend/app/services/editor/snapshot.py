"""Read-side editor projections: revisions, shot versions, assets, renders.

Everything here is pure projection over rows the caller already authorized;
none of it mutates state, spends credits, or enqueues work. The write-side
rules (revision assignment, promotion, preview isolation) live in
`services/editor/timeline.py` and `services/editor/render_state.py`.

Preview URLs are deliberately narrow: a playable URL is issued only for a
completed generation the caller owns whose object lives under
`generations/{user_id}/`. In-flight, failed, and other users' versions get no
URL at all, and `preview_expires_at` lets the editor refresh before playback
breaks (the presigned TTL outlives many editing sessions, not all of them).
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.mappers.project import public_workflow_error_message
from app.models.asset import Asset
from app.models.generation import Generation
from app.models.project import Project, Shot
from app.models.render_job import RenderJob
from app.services.asset_library.catalog import load_manifest
from app.services.editor.timeline import stored_revision
from app.services.storage.s3 import presign_download

GENERATION_PREFIX = "generations"
MASTER_PURPOSE = "master"
PREVIEW_PURPOSE = "preview"


def timeline_revision(project: Project) -> int:
    """The stored editor revision. Missing/v1 documents report 0."""
    metadata = project.metadata_json or {}
    return stored_revision(metadata.get("editor_timeline"))


def shot_versions(shots: Iterable[Shot]) -> dict[str, str | None]:
    """`{shotId: selectedGenerationId}` used for snapshot comparison."""
    return {shot.id: shot.generation_id for shot in shots}


def edit_unlocked(shots: Iterable[Shot]) -> bool:
    """The Edit tab unlocks at one completed clip (plan section 1.2)."""
    return any(
        shot.status == "completed" and bool(shot.generation_id) for shot in shots
    )


def asset_catalog_version() -> str:
    return load_manifest().version


def _owned_generation_key(key: str | None, user_id: str) -> bool:
    return bool(key) and key.startswith(f"{GENERATION_PREFIX}/{user_id}/")


def generation_preview(
    generation: Generation | None,
    user_id: str,
    *,
    now: datetime | None = None,
) -> dict[str, Any] | None:
    """Presigned playback fields for one generation, or None when unsafe."""
    if generation is None or generation.status != "completed":
        return None
    if generation.user_id != user_id:
        return None
    if not _owned_generation_key(generation.output_s3_key, user_id):
        return None
    issued = now or datetime.now(UTC)
    ttl = settings.s3_presigned_ttl_seconds
    thumbnail_url = None
    if _owned_generation_key(generation.thumbnail_s3_key, user_id):
        thumbnail_url = presign_download(generation.thumbnail_s3_key, expires=ttl)
    return {
        "preview_url": presign_download(generation.output_s3_key, expires=ttl),
        "thumbnail_url": thumbnail_url,
        "preview_generation_id": generation.id,
        "preview_expires_at": (issued + timedelta(seconds=ttl)).isoformat(),
    }


def generation_version_dict(
    generation: Generation,
    *,
    selected: bool,
    user_id: str,
    now: datetime | None = None,
) -> dict[str, Any]:
    return {
        "id": generation.id,
        "status": generation.status,
        "selected": selected,
        "created_at": generation.created_at,
        "completed_at": generation.completed_at,
        "duration_seconds": (
            float(generation.duration_seconds)
            if generation.duration_seconds is not None
            else None
        ),
        "error_message": public_workflow_error_message(generation.error_message),
        **(generation_preview(generation, user_id, now=now) or {}),
    }


async def load_generations(
    session: AsyncSession, generation_ids: Iterable[str]
) -> dict[str, Generation]:
    ids = [generation_id for generation_id in generation_ids if generation_id]
    if not ids:
        return {}
    rows = (
        await session.execute(select(Generation).where(Generation.id.in_(ids)))
    ).scalars().all()
    return {row.id: row for row in rows}


async def latest_render_job(
    session: AsyncSession,
    project_id: str,
    *,
    purpose: str | None = None,
) -> RenderJob | None:
    stmt = select(RenderJob).where(RenderJob.project_id == project_id)
    if purpose is not None:
        stmt = stmt.where(RenderJob.render_purpose == purpose)
    stmt = stmt.order_by(RenderJob.created_at.desc()).limit(1)
    return (await session.execute(stmt)).scalar_one_or_none()


async def latest_active_preview(
    session: AsyncSession, project_id: str
) -> RenderJob | None:
    from app.services.editor.render_state import ACTIVE_STATUSES

    stmt = (
        select(RenderJob)
        .where(
            RenderJob.project_id == project_id,
            RenderJob.render_purpose == PREVIEW_PURPOSE,
            RenderJob.status.in_(sorted(ACTIVE_STATUSES)),
        )
        .order_by(RenderJob.created_at.desc())
        .limit(1)
    )
    return (await session.execute(stmt)).scalar_one_or_none()


def render_job_dict(job: RenderJob) -> dict[str, Any]:
    return {
        "id": job.id,
        "purpose": job.render_purpose or MASTER_PURPOSE,
        "status": job.status,
        "step": job.current_step,
        "progress": job.progress_percent,
        "timeline_revision": job.timeline_revision,
        "shot_versions": job.shot_versions_json or {},
        "output_url": (
            presign_download(job.output_s3_key) if job.output_s3_key else None
        ),
        "duration_seconds": (
            float(job.duration_seconds) if job.duration_seconds is not None else None
        ),
        "truncated": bool((job.manifest_json or {}).get("truncated", False)),
        "error": public_workflow_error_message(job.error),
        "created_at": job.created_at,
        "started_at": job.started_at,
        "completed_at": job.completed_at,
    }


async def captions_available(
    session: AsyncSession, project_id: str, user_id: str
) -> bool:
    stmt = (
        select(Asset.id)
        .where(
            Asset.project_id == project_id,
            Asset.user_id == user_id,
            Asset.type == "captions",
        )
        .limit(1)
    )
    return (await session.execute(stmt)).scalar_one_or_none() is not None


def project_asset_dict(asset: Asset) -> dict[str, Any]:
    metadata: Mapping[str, Any] = asset.asset_metadata or {}
    return {
        "id": asset.id,
        "type": asset.type,
        "file_name": metadata.get("file_name") or asset.s3_key.rsplit("/", 1)[-1],
        "mime_type": asset.mime_type,
        "duration_seconds": (
            float(asset.duration_seconds) if asset.duration_seconds is not None else None
        ),
        "preview_url": presign_download(asset.s3_key),
        "created_at": asset.created_at,
    }
