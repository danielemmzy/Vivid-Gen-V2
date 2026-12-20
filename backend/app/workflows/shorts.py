"""V2 Phase 15 (spec §36-§37): Video -> Shorts.

Does NOT go through orchestration/planner.py or executor.py — those plan
and generate NEW footage; this selects and reframes clips from footage
that already exists. Pipeline, all real (no stub steps): download source
video -> transcribe (TranscriptionProvider) -> highlight detection
(orchestration/highlights.py, a separate smaller LLM call) -> for each
candidate, trim + center-crop to 9:16 (services/media/ffmpeg.py's
`trim_and_reframe_clip`) -> upload each as an Asset row.

NOT implemented: burning captions onto each Short automatically (the
primitive exists — `ffmpeg.burn_captions` — but wiring per-clip caption
timing from the original transcript into each trimmed clip's own
timeline needs timestamp-offset math this pass didn't do) and reusing an
already-existing Asset if `repurpose.py` calls this on a video that's
already been transcribed before (currently re-transcribes every time,
which is correct but wasteful if called twice on the same source).
"""
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import InvalidGenerationParamsError
from app.core.logging import get_logger
from app.models.asset import Asset
from app.orchestration.highlights import detect_highlights
from app.services.media.ffmpeg import trim_and_reframe_clip
from app.services.providers.audio.registry import get_transcription_provider
from app.services.storage.inventory import register_stored_file
from app.services.storage.s3 import download_to_path, upload_from_path

logger = get_logger(__name__)

SHORTS_JOB_KEY = "shorts_job"


class ShortsRequest(BaseModel):
    source_video_s3_key: str
    max_clips: int = Field(default=5, ge=1, le=10)


def shorts_job_state(project) -> dict | None:
    """The persisted Shorts run for a project, if this project ever started one."""
    metadata = getattr(project, "metadata_json", None) or {}
    state = metadata.get(SHORTS_JOB_KEY)
    return dict(state) if isinstance(state, dict) else None


def record_shorts_job(
    project,
    *,
    status: str,
    source_key: str,
    max_clips: int,
    clip_ids: list[str] | None = None,
    error: str | None = None,
) -> dict:
    """Persist Shorts progress so an interrupted request is recoverable.

    Clips are appended as they are produced, so a client that lost the
    response can read back whatever finished instead of re-uploading the
    source and paying for a second transcription.
    """
    previous = shorts_job_state(project) or {}
    state = {
        "status": status,
        "source_key": source_key,
        "max_clips": int(max_clips),
        "clip_ids": list(clip_ids if clip_ids is not None else previous.get("clip_ids") or []),
        "error": error if error is not None else (None if status != "failed" else previous.get("error")),
        "started_at": previous.get("started_at") or datetime.now(UTC).isoformat(),
        "updated_at": datetime.now(UTC).isoformat(),
    }
    project.metadata_json = {**(getattr(project, "metadata_json", None) or {}), SHORTS_JOB_KEY: state}
    return state


def validate_owned_media_key(key: str, *, user_id: str, input_prefix: str) -> bool:
    input_prefix = input_prefix.rstrip("/")
    owned_uploads = (
        f"{input_prefix}/{user_id}/direct/shortsSource/",
        f"{input_prefix}/{user_id}/verified/shortsSource/",
    )
    owned_generated = f"generations/{user_id}/"
    if ".." in key.split("/") or not (key.startswith(owned_uploads) or key.startswith(owned_generated)):
        raise InvalidGenerationParamsError(
            "Choose a verified video uploaded to this account or a video already in your library.",
            details={"reason": "source_asset_not_owned"},
        )
    return True


async def generate_shorts(session: AsyncSession, user_id: str, project, body: ShortsRequest) -> list[Asset]:
    """Run the Shorts pipeline with persisted, resumable job state."""
    try:
        return await _run_shorts(session, user_id, project, body)
    except Exception as exc:
        await session.rollback()
        record_shorts_job(
            project,
            status="failed", source_key=body.source_video_s3_key,
            max_clips=body.max_clips, error=str(exc)[:500],
        )
        await session.commit()
        raise


async def _run_shorts(session: AsyncSession, user_id: str, project, body: ShortsRequest) -> list[Asset]:
    project_id = project.id
    if shorts_job_state(project) is None:
        record_shorts_job(
            project,
            status="processing", source_key=body.source_video_s3_key,
            max_clips=body.max_clips, clip_ids=[],
        )
        await session.commit()
    with tempfile.TemporaryDirectory() as tmpdir:
        source_local = str(Path(tmpdir) / "source.mp4")
        download_to_path(body.source_video_s3_key, source_local)

        # Whisper (the default transcription provider) transcribes audio
        # files; most video containers work fine passed directly to it, so
        # no separate audio-extraction step here — if that turns out not
        # to hold for a given container/codec, extract audio with ffmpeg
        # first (not needed for the common mp4/aac case).
        provider = get_transcription_provider()
        segments = await provider.transcribe(audio_path=source_local)
        if not segments:
            logger.warning("shorts_no_transcript", project_id=project_id)
            record_shorts_job(
                project,
                status="completed", source_key=body.source_video_s3_key,
                max_clips=body.max_clips, clip_ids=[],
            )
            await session.commit()
            return []

        highlight_plan = await detect_highlights(transcript_segments=segments, max_candidates=body.max_clips)

        assets: list[Asset] = []
        for candidate in highlight_plan.candidates:
            clip_local = str(tmp_path := Path(tmpdir) / f"short_{uuid4().hex}.mp4")
            await trim_and_reframe_clip(
                source_local, str(tmp_path),
                start_seconds=candidate.start_seconds, end_seconds=candidate.end_seconds,
            )
            output_key = f"generations/{user_id}/projects/{project_id}/shorts/{uuid4().hex}.mp4"
            upload_from_path(clip_local, output_key, "video/mp4")

            asset = Asset(
                id="asset_" + uuid4().hex, project_id=project_id, user_id=user_id, type="video",
                source="render", s3_key=output_key,
                duration_seconds=candidate.end_seconds - candidate.start_seconds,
                asset_metadata={"reason": candidate.reason, "hook_score": candidate.hook_score, "kind": "short"},
            )
            session.add(asset)
            await register_stored_file(
                session,
                user_id=user_id,
                project_id=project_id,
                storage_key=output_key,
                category="generated",
                source_record_type="asset",
                source_record_id=asset.id,
                content_type="video/mp4",
                size_bytes=Path(clip_local).stat().st_size,
                metadata={"purpose": "short_clip"},
            )
            assets.append(asset)
            # Persist each finished clip so an interrupted run stays recoverable.
            record_shorts_job(
                project,
                status="processing", source_key=body.source_video_s3_key,
                max_clips=body.max_clips, clip_ids=[created.id for created in assets],
            )
            await session.commit()

        record_shorts_job(
            project,
            status="completed", source_key=body.source_video_s3_key,
            max_clips=body.max_clips, clip_ids=[created.id for created in assets],
        )
        await session.commit()
        logger.info("shorts_generated", project_id=project_id, count=len(assets))
        return assets
