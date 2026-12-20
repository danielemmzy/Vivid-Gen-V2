"""Pure render-state rules: master promotion, staleness, preview isolation.

Decision 8 (approved): keep one current master export, preserve immutable
render-job outputs and snapshots, never let a failed render replace the last
good master, and never let an older render job overwrite a newer successful
export.

The database transaction that performs the promotion lives in
`jobs/production.py` (Phase 2). This module holds the rules so they are
testable without Postgres and identical for master and preview paths.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

RenderPurpose = Literal["master", "preview"]

MASTER_PURPOSE: RenderPurpose = "master"
PREVIEW_PURPOSE: RenderPurpose = "preview"

STATUS_QUEUED = "queued"
STATUS_PREPARING = "preparing"
STATUS_RENDERING = "rendering"
STATUS_UPLOADING = "uploading"
STATUS_COMPLETED = "completed"
STATUS_FAILED = "failed"
STATUS_READY = "ready"

ACTIVE_STATUSES = frozenset(
    {STATUS_QUEUED, STATUS_PREPARING, STATUS_RENDERING, STATUS_UPLOADING}
)
TERMINAL_STATUSES = frozenset({STATUS_COMPLETED, STATUS_FAILED})

REASON_NOT_COMPLETED = "not_completed"
REASON_NOT_MASTER = "not_master"
REASON_MISSING_OUTPUT = "missing_output"
REASON_AMBIGUOUS_ORDER = "ambiguous_order"
REASON_STALE_RENDER = "stale_render"
REASON_NO_CURRENT_MASTER = "no_current_master"


@dataclass(frozen=True)
class CurrentMaster:
    """The promoted master pointer already stored on the project."""

    render_job_id: str | None
    created_at: datetime | None
    timeline_revision: int | None
    output_s3_key: str | None


@dataclass(frozen=True)
class PromotionDecision:
    allowed: bool
    reason: str

    def __bool__(self) -> bool:  # allows `if decision:`
        return self.allowed


def can_promote_master(
    *,
    status: str,
    purpose: str,
    output_s3_key: str | None,
    candidate_created_at: datetime | None,
    candidate_job_id: str,
    current_master: CurrentMaster | None,
) -> PromotionDecision:
    """Whether this render job may become the project's current master.

    Only a completed master render with a real output can promote. If a master
    already exists, ordering is decided by the render job's start time, not by
    completion time or timeline revision: a job that was queued earlier must not
    replace a newer export even if it finishes later.
    """
    if status != STATUS_COMPLETED:
        return PromotionDecision(False, REASON_NOT_COMPLETED)
    if purpose != MASTER_PURPOSE:
        return PromotionDecision(False, REASON_NOT_MASTER)
    if not output_s3_key or not str(output_s3_key).strip():
        return PromotionDecision(False, REASON_MISSING_OUTPUT)
    if current_master is None or not current_master.render_job_id:
        return PromotionDecision(True, REASON_NO_CURRENT_MASTER)
    if current_master.render_job_id == candidate_job_id:
        return PromotionDecision(True, REASON_NO_CURRENT_MASTER)
    if candidate_created_at is None or current_master.created_at is None:
        # Cannot prove this attempt is newer; keeping the last good master is
        # safer than overwriting it with an ambiguous attempt.
        return PromotionDecision(False, REASON_AMBIGUOUS_ORDER)
    if candidate_created_at <= current_master.created_at:
        return PromotionDecision(False, REASON_STALE_RENDER)
    return PromotionDecision(True, REASON_NO_CURRENT_MASTER)


def promote_master_update(
    *,
    status: str,
    purpose: str,
    output_s3_key: str | None,
    duration_seconds: float | None,
    timeline_revision: int | None,
    candidate_created_at: datetime | None,
    candidate_job_id: str,
    current_master: CurrentMaster | None,
) -> dict[str, Any] | None:
    """The exact project fields to update, or None when promotion is refused.

    Preview renders always return None, so the caller cannot accidentally point
    `project.output_s3_key` at a preview file.
    """
    decision = can_promote_master(
        status=status,
        purpose=purpose,
        output_s3_key=output_s3_key,
        candidate_created_at=candidate_created_at,
        candidate_job_id=candidate_job_id,
        current_master=current_master,
    )
    if not decision.allowed:
        return None
    return {
        "output_s3_key": output_s3_key,
        "output_duration_seconds": duration_seconds,
        "rendered_revision": timeline_revision,
        "rendered_render_job_id": candidate_job_id,
    }


def is_terminal(status: str) -> bool:
    return status in TERMINAL_STATUSES


def project_status_after_render_failure(*, has_previous_master: bool) -> str:
    """Project status to restore when a master render fails or is superseded.

    Plan 4.4: a failed render leaves the previous master pointer, master asset,
    and project status intact  - only the failed `RenderJob` records the error.
    A playable master therefore means the project stays `ready` (the editor
    still shows the last good export and offers a retry). A first render that
    never produced a master has nothing to fall back to, so the project is
    `failed`; leaving it in `assembling` forever would be worse.
    """
    return STATUS_READY if has_previous_master else STATUS_FAILED


def is_active(status: str) -> bool:
    return status in ACTIVE_STATUSES


def preview_may_mutate_project() -> bool:
    """Previews never change project status, master assets, or credits.

    Kept as an explicit, greppable rule instead of an implicit `if purpose`
    scattered through the job: any future preview code must call this and get
    False.
    """
    return False


def preview_snapshot_is_current(
    *,
    requested_revision: int | None,
    requested_shot_versions: Mapping[str, str | None] | None,
    current_revision: int,
    current_shot_versions: Mapping[str, str | None],
) -> bool:
    """Whether the queued preview still represents the editor state requested.

    A preview worker cannot silently advance a job to whatever happens to be
    current when it starts. Missing legacy snapshots also fail closed.
    """
    return (
        requested_revision is not None
        and requested_shot_versions is not None
        and requested_revision == current_revision
        and dict(requested_shot_versions) == dict(current_shot_versions)
    )


def render_stale_reasons(
    *,
    latest_master: Mapping[str, Any] | None,
    timeline_revision: int,
    shot_versions: Mapping[str, str | None],
) -> list[str]:
    """Why the current editor state differs from the last successful master.

    Returns an empty list only when a completed master exists and both its
    timeline revision and every shot's generation id match.
    """
    if not latest_master or latest_master.get("status") != STATUS_COMPLETED:
        return ["never_rendered"]
    reasons: list[str] = []
    if latest_master.get("timeline_revision") != timeline_revision:
        reasons.append("timeline_edited")
    rendered_versions = latest_master.get("shot_versions") or {}
    if isinstance(rendered_versions, Mapping):
        if dict(rendered_versions) != dict(shot_versions):
            reasons.append("shot_regenerated")
    else:
        reasons.append("shot_regenerated")
    return reasons


def is_render_stale(
    *,
    latest_master: Mapping[str, Any] | None,
    timeline_revision: int,
    shot_versions: Mapping[str, str | None],
) -> bool:
    return bool(
        render_stale_reasons(
            latest_master=latest_master,
            timeline_revision=timeline_revision,
            shot_versions=shot_versions,
        )
    )


def preview_is_truncated(*, requested_duration_seconds: float, preview_max_seconds: float) -> bool:
    """True when a preview would cover less than the full timeline.

    The caller must surface this in the job response and the UI label; previews
    are never silently shortened.
    """
    return float(requested_duration_seconds) > float(preview_max_seconds) + 1e-9


def preview_output_duration(*, requested_duration_seconds: float, preview_max_seconds: float) -> float:
    return min(max(float(requested_duration_seconds), 0.0), float(preview_max_seconds))


def supersede_previous_attempt(job: Any, *, now: datetime) -> bool:
    """Retire a crashed attempt's non-terminal render job before a retry.

    A worker that dies mid-render leaves its RenderJob in a queued/preparing/
    rendering state forever. The retry records a fresh attempt, so the previous
    row must become terminal, otherwise progress reporting shows two live
    renders for one master and the stale row never resolves.

    Returns True when the job was retired. A terminal job is left untouched.
    """
    status = str(getattr(job, "status", "") or "")
    if status not in ACTIVE_STATUSES:
        return False
    job.status = STATUS_FAILED
    job.error = "superseded_by_retry"
    job.completed_at = now
    return True


def interrupted_render_deadline_seconds(movie_assembly_max_seconds: int) -> int:
    """How long a non-terminal render may stay silent before it is recovered.

    ARQ stops a job at ``job_timeout`` and retries it up to three times, so the
    sweep must outlast a full retry cycle and never fail work that is still
    running.
    """
    return max(1800, int(movie_assembly_max_seconds) * 2)
