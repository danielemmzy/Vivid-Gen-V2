"""Typed application exceptions. Routers never build ad-hoc HTTPException
dicts for domain errors — they raise one of these, and a single handler in
main.py maps it to an HTTP response. This keeps error shape consistent and
means we can log/alert on them centrally by exception type."""
from typing import Any


class VividGenError(Exception):
    """Base class for all domain errors. `code` is a stable machine-readable
    identifier the frontend can switch on; `http_status` picks the response."""
    http_status: int = 400
    code: str = "ERROR"

    def __init__(self, message: str, *, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.message = message
        self.details = details or {}

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, **self.details}


class InsufficientCreditsError(VividGenError):
    http_status = 402
    code = "INSUFFICIENT_CREDITS"


class ModelNotFoundError(VividGenError):
    http_status = 400
    code = "MODEL_NOT_FOUND"


class UnsupportedModelForTypeError(VividGenError):
    http_status = 400
    code = "UNSUPPORTED_MODEL_FOR_TYPE"


class InvalidGenerationParamsError(VividGenError):
    http_status = 400
    code = "INVALID_GENERATION_PARAMS"


class IdempotencyConflictError(VividGenError):
    http_status = 409
    code = "IDEMPOTENCY_KEY_REUSED"


class StoredFileConflictError(VividGenError):
    http_status = 409
    code = "STORED_FILE_CONFLICT"


class ProviderSubmissionError(VividGenError):
    http_status = 502
    code = "PROVIDER_SUBMISSION_FAILED"


class ProviderOutcomeUnknownError(ProviderSubmissionError):
    """Submission may have reached the provider, so credits must stay held."""
    code = "PROVIDER_OUTCOME_UNKNOWN"
    outcome_unknown = True

    def __init__(self, message: str, *, request_id: str | None = None):
        super().__init__(message)
        self.request_id = request_id


class ProviderTimeoutError(VividGenError):
    http_status = 504
    code = "PROVIDER_TIMEOUT"


class GenerationNotFoundError(VividGenError):
    http_status = 404
    code = "GENERATION_NOT_FOUND"


class GenerationResultUnavailableError(VividGenError):
    http_status = 409
    code = "GENERATION_RESULT_UNAVAILABLE"


class ContentModerationError(VividGenError):
    http_status = 422
    code = "CONTENT_REJECTED"


class RateLimitExceededError(VividGenError):
    http_status = 429
    code = "RATE_LIMIT_EXCEEDED"


class ConcurrencyLimitExceededError(VividGenError):
    http_status = 429
    code = "TOO_MANY_ACTIVE_GENERATIONS"


class UnauthorizedError(VividGenError):
    http_status = 401
    code = "UNAUTHORIZED"


class ForbiddenError(VividGenError):
    http_status = 403
    code = "FORBIDDEN"


class GenerationsDisabledError(VividGenError):
    http_status = 503
    code = "GENERATIONS_DISABLED"


class ProductionQuoteApprovalRequiredError(VividGenError):
    """A billable Director action has no persisted, user-approved quote."""
    http_status = 503
    code = "PRODUCTION_QUOTE_APPROVAL_REQUIRED"


class ProjectNotFoundError(VividGenError):
    http_status = 404
    code = "PROJECT_NOT_FOUND"


class PlanningJobNotFoundError(VividGenError):
    """A status poll for a job id that does not exist under this project —
    expired, mistyped, or another user's. Separate from ProjectNotFoundError
    so the client can tell "your storyboard is gone" from "that poll is
    stale" and stop polling the right thing."""

    http_status = 404
    code = "PLANNING_JOB_NOT_FOUND"


class CharacterNotFoundError(VividGenError):
    http_status = 404
    code = "CHARACTER_NOT_FOUND"


class ProjectLimitExceededError(VividGenError):
    http_status = 400
    code = "PROJECT_LIMIT_EXCEEDED"


class PlanValidationError(VividGenError):
    """Raised by orchestration/plan_validator.py. `details["errors"]` is the
    full list of validation problems, not just the first — the frontend
    shows all of them at once rather than making the user fix-and-resubmit
    one at a time."""
    http_status = 422
    code = "PLAN_VALIDATION_FAILED"


class RenderJobNotFoundError(VividGenError):
    http_status = 404
    code = "RENDER_JOB_NOT_FOUND"


class ShotNotFoundError(VividGenError):
    """A shot id that does not exist under the authorized project. Separate
    from ProjectNotFoundError so the editor can stop retrying one version
    list without treating the whole project as gone."""
    http_status = 404
    code = "SHOT_NOT_FOUND"


class ExportNotFoundError(VividGenError):
    http_status = 404
    code = "EXPORT_NOT_FOUND"


class ProjectNotRenderableError(VividGenError):
    """Raised by services/export/service.py when an export is requested
    against a project that has no completed master yet."""
    http_status = 400
    code = "PROJECT_NOT_RENDERABLE"


class UnsupportedUploadTypeError(VividGenError):
    http_status = 400
    code = "UNSUPPORTED_UPLOAD_TYPE"


class UploadValidationUnavailableError(VividGenError):
    http_status = 503
    code = "UPLOAD_VALIDATION_UNAVAILABLE"


class GenerationNotCancellableError(VividGenError):
    http_status = 400
    code = "GENERATION_NOT_CANCELLABLE"


class ProjectNotCancellableError(VividGenError):
    http_status = 400
    code = "PROJECT_NOT_CANCELLABLE"


class ProjectArchiveConflictError(VividGenError):
    """Raised when restoring a project would create a second active project.

    PD-77/PD-78: one active project at a time, no automatic archive. The user
    must archive or delete another project first.
    """

    http_status = 409
    code = "PROJECT_ARCHIVE_CONFLICT"


# --- gap-closure (0007): Production domain ---

class ProductionNotFoundError(VividGenError):
    http_status = 404
    code = "PRODUCTION_NOT_FOUND"


class ProductionNotCancellableError(VividGenError):
    http_status = 400
    code = "PRODUCTION_NOT_CANCELLABLE"


class InvalidDagError(VividGenError):
    """Raised by orchestration/dag.py's validation pass — a cycle, a
    dangling edge (references a task not in this production), or a
    duplicate edge. A production is never allowed to start executing
    with a DAG that fails this check; `details["errors"]` carries every
    problem found, not just the first."""
    http_status = 422
    code = "INVALID_PRODUCTION_DAG"


class InsufficientProductionBudgetError(VividGenError):
    """Raised by services/production/budget_service.py when a
    production's estimated cost exceeds the user's available balance at
    reservation time."""
    http_status = 402
    code = "INSUFFICIENT_PRODUCTION_BUDGET"


class ProductionBudgetNotFoundError(VividGenError):
    http_status = 404
    code = "PRODUCTION_BUDGET_NOT_FOUND"


# --- Round 4: Asset/Model/Audio routers, Product domain ---

class ProductNotFoundError(VividGenError):
    http_status = 404
    code = "PRODUCT_NOT_FOUND"


class ProviderNotConfiguredError(VividGenError):
    """Raised (or, more often, just returned as an explicit
    ProviderAvailabilityStatus.NOT_CONFIGURED result — routers generally
    prefer that to raising, so a missing stock/music provider degrades
    gracefully rather than failing a whole scene) when a provider needs
    credentials that aren't present. Distinct from a runtime provider
    failure — see core/constants.py::ProviderAvailabilityStatus."""
    http_status = 424
    code = "PROVIDER_NOT_CONFIGURED"


class AssetResolutionError(VividGenError):
    """Raised by orchestration/asset_router.py when no candidate asset
    could be resolved for a scene's requirement through any source."""
    http_status = 422
    code = "ASSET_RESOLUTION_FAILED"


class CaptionTrackNotFoundError(VividGenError):
    http_status = 404
    code = "CAPTION_TRACK_NOT_FOUND"


# --- V1 editor + assets library (Phase 0 contracts) ---

class EditorTimelineInvalid(VividGenError):
    """Raised when an editor timeline document fails structural validation.

    `details["errors"]` carries every problem found as
    `{"path": "clips.2.duration", "message": "..."}` so the editor can point at
    the exact field instead of showing a single generic message.
    """
    http_status = 422
    code = "EDITOR_TIMELINE_INVALID"


class EditorTimelineConflict(VividGenError):
    """Raised when a save's `base_revision` is stale.

    `details` carries the stored `current_revision` and `current_timeline` so
    the client can show the conflict and let the user rebase; no write occurs.
    """
    http_status = 409
    code = "EDITOR_TIMELINE_CONFLICT"


class EditorRenderBlocked(VividGenError):
    """A master render cannot start (unfinished tasks, one already running, a
    stale locked asset, or no renderable clips). `details["reason"]` is a
    stable machine-readable value, not prose."""
    http_status = 409
    code = "EDITOR_RENDER_BLOCKED"


class PreviewRenderConflict(VividGenError):
    """A preview render is already queued/running for this project. Preview
    renders are single-flight so one project cannot queue unbounded renders."""
    http_status = 409
    code = "PREVIEW_RENDER_CONFLICT"


class PreviewRenderUnavailable(VividGenError):
    """The preview render job is not wired yet (Phase 2).

    The endpoint still performs the real authorization, timeline, entitlement,
    and single-flight checks first; only the renderer/worker is missing. A
    clear, machine-readable 503 is preferable to queueing a job no worker
    consumes or pretending an approximate preview exists.
    """
    http_status = 503
    code = "PREVIEW_RENDER_UNAVAILABLE"


class ExportPricingUnavailable(VividGenError):
    """Fail closed until full-quality export pricing can be quoted and approved."""
    http_status = 503
    code = "EXPORT_PRICING_UNAVAILABLE"


class AssetEntitlementRequired(VividGenError):
    """A premium library asset is requested by a plan without `premium_assets`.
    Enforced identically at catalog listing, timeline save, and render build."""
    http_status = 403
    code = "ASSET_ENTITLEMENT_REQUIRED"


class BrandKitPricingUnavailable(VividGenError):
    """An extra brand kit needs a quoted, confirmed credit purchase."""
    http_status = 503
    code = "BRAND_KIT_PRICING_UNAVAILABLE"


class AssetNotFoundError(VividGenError):
    http_status = 404
    code = "ASSET_NOT_FOUND"


class AssetFileMissingError(VividGenError):
    """The manifest references media that is not present in the library
    bucket, or a project asset's object no longer exists. Render fails loudly
    rather than silently dropping the layer."""
    http_status = 424
    code = "ASSET_FILE_MISSING"


class StorageAccessDeniedError(VividGenError):
    """Object storage refused the request (403 / expired or invalid keys).

    Distinct from `AssetFileMissingError` on purpose: an operator-fixable
    credential or bucket-policy problem must never be reported to a user as
    "your media is missing" or "the scene is not ready"."""
    http_status = 503
    code = "STORAGE_ACCESS_DENIED"


class StorageUnavailableError(VividGenError):
    """Object storage could not be reached, or returned an unexpected error."""
    http_status = 503
    code = "STORAGE_UNAVAILABLE"


class InvalidAssetQuery(VividGenError):
    """An unknown asset-library category or tier was requested."""
    http_status = 422
    code = "INVALID_ASSET_QUERY"


class MediaCapabilityMissing(VividGenError):
    """The deployment image lacks a required FFmpeg filter, encoder, or font.

    Raised by `services/media/preflight.py` at startup/CI time with
    `details["missing"]` and `details["remedy"]`, so a broken image fails fast
    with an actionable message instead of mid-render."""
    http_status = 503
    code = "MEDIA_CAPABILITY_MISSING"


class ShortsJobInProgress(VividGenError):
    """A Shorts run for this source video is already processing.

    The pipeline transcribes and re-frames inside the request; a second
    submission would pay for the same work twice and create duplicate clips,
    so the caller is told to read the persisted job back instead.
    """
    http_status = 409
    code = "SHORTS_JOB_IN_PROGRESS"
