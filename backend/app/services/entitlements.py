"""Centralized, inspectable plan entitlements.

Credit-first model: credits pay for generation, and no monthly video-seconds
allowance can block a user who can pay. A subscription decides *what* is
available (premium models, advanced features) and how much may run at once;
concurrency is an infrastructure guard that never looks at the balance.

`get_monthly_usage` is still computed and exposed for analytics (see
routers/account.py) but is intentionally not consulted by any generation
gate.
"""
from datetime import datetime, timezone
from sqlalchemy import func, select, or_, and_
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.config import settings
from app.core.exceptions import VividGenError
from app.models.generation import Generation
from app.models.user_entitlement import UserEntitlement
from app.models.project import Project
from app.models.production import Production
from app.models.production_plan import ProductionPlanRecord

PLAN_CATALOG: dict[str, dict] = {
    "free": {"label": "Free", "monthly_video_seconds": settings.free_plan_monthly_video_seconds,
             "max_concurrent_generations": settings.free_plan_max_concurrent_generations,
             "max_project_duration_seconds": settings.free_plan_max_project_duration_seconds,
             "features": ["text_to_video", "image_to_video", "url_to_video", "presentation", "stock_search", "captions", "audio_mixing", "brand_kits"]},
    "creator": {"label": "Creator", "monthly_video_seconds": 1800, "max_concurrent_generations": 3,
                 "max_project_duration_seconds": 300,
                 "features": ["text_to_video", "image_to_video", "url_to_video", "presentation", "stock_search", "captions", "audio_mixing", "voice_cloning", "brand_kits", "long_form", "premium_models"]},
    "studio": {"label": "Studio", "monthly_video_seconds": 10000, "max_concurrent_generations": 6,
               "max_project_duration_seconds": 600,
               "features": ["text_to_video", "image_to_video", "url_to_video", "presentation", "stock_search", "captions", "audio_mixing", "voice_cloning", "brand_kits", "priority_queue", "long_form", "premium_models"]},
}
# Premium AI models are a subscription feature; every other model stays
# available to any user who can pay for it with credits.
PREMIUM_MODEL_FEATURE = "premium_models"
_PREMIUM_QUALITY_TIER = "premium"
_ACTIVE_STATUSES = ("queued", "reserving_credits", "processing", "postprocessing", "completed")
# Production statuses that mean "this run is actually consuming the allowance",
# as opposed to a plan that was produced but never started.
_IN_FLIGHT_PRODUCTION_STATUSES = ("queued", "running", "paused")


class EntitlementDenied(VividGenError):
    http_status = 403
    code = "PLAN_ENTITLEMENT_REQUIRED"


def _month_start(now: datetime | None = None) -> datetime:
    now = now or datetime.now(timezone.utc)
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


async def get_user_entitlement(session: AsyncSession, user_id: str) -> dict:
    # This endpoint only needs policy columns; avoid materializing the full
    # entitlement row (including any future metadata/blob columns).
    record = (await session.execute(
        select(UserEntitlement.plan_key, UserEntitlement.overrides, UserEntitlement.updated_at)
        .where(UserEntitlement.user_id == user_id)
    )).first()
    plan_key = record[0] if record and record[0] in PLAN_CATALOG else "free"
    plan = dict(PLAN_CATALOG[plan_key])
    if record and record[1]:
        # Only allow documented numeric limit overrides; never accept feature lists from user requests.
        for key in ("monthly_video_seconds", "max_concurrent_generations", "max_project_duration_seconds"):
            value = record[1].get(key)
            if isinstance(value, int) and value >= 0:
                plan[key] = value
    return {"plan_key": plan_key, **plan, "updated_at": record[2].isoformat() if record and record[2] else None}


def required_plan_for_model(model: dict) -> str | None:
    """The cheapest plan that unlocks this model, or None for basic models.

    Derived from the catalog's `quality_tier` so a newly added premium model
    is gated automatically instead of depending on a hand-maintained list.
    """
    return "creator" if model.get("quality_tier") == _PREMIUM_QUALITY_TIER else None


def has_premium_model_access(entitlement: dict) -> bool:
    return PREMIUM_MODEL_FEATURE in entitlement.get("features", [])


def capability_has_premium_models(capability: str) -> bool:
    """True when a capability can only be served (at its best tier) by a
    subscription-only model — used to return a plan error instead of a
    misleading "no model available" one."""
    from app.services.providers.fal.catalog import MODELS
    return any(
        model.get("enabled", True) and model.get("type") == capability and required_plan_for_model(model)
        for model in MODELS.values()
    )


async def _count_active_generations(
    session: AsyncSession, user_id: str, *, exclude_generation_id: str | None = None,
) -> int:
    stmt = select(func.count(Generation.id)).where(
        Generation.user_id == user_id,
        Generation.status.in_(("queued", "reserving_credits", "processing", "postprocessing")),
    )
    if exclude_generation_id:
        stmt = stmt.where(Generation.id != exclude_generation_id)
    return int((await session.execute(stmt)).scalar_one())


async def require_model_access(session: AsyncSession, user_id: str, model: dict) -> dict:
    """Raise unless the user's plan includes this model's quality tier."""
    entitlement = await get_user_entitlement(session, user_id)
    required_plan = required_plan_for_model(model)
    if required_plan and not has_premium_model_access(entitlement):
        from app.monitoring.metrics import entitlement_block_total
        entitlement_block_total.labels(entitlement["plan_key"], "premium_model").inc()
        raise EntitlementDenied(
            f"{model['name']} is a premium model included with the Creator and Studio plans.",
            details={
                "plan_key": entitlement["plan_key"], "model_id": model["id"],
                "required_plan": required_plan, "upgrade_required": True,
            },
        )
    return entitlement


async def get_monthly_usage(session: AsyncSession, user_id: str, *, exclude_project_id: str | None = None) -> dict:
    """Analytics/summary of the current month's video usage.

    Credit-first: this report is never a generation gate. Credits pay for
    work; this only tells the user (and support) how much video was made.
    """
    start = _month_start()
    # Standalone jobs use their verified generation duration. Movie-shot jobs
    # are excluded here because their inference duration can exceed timeline
    # duration; active movie plans reserve their requested duration below.
    standalone = (await session.execute(
        select(func.coalesce(func.sum(Generation.duration_seconds), 0), func.count(Generation.id))
        .where(Generation.user_id == user_id, Generation.project_id.is_(None),
               or_(and_(Generation.status == "completed", or_(Generation.completed_at >= start, Generation.created_at >= start)),
                   and_(Generation.status.in_(("queued", "reserving_credits", "processing", "postprocessing")))))
    )).first()
    project_stmt = select(
        func.coalesce(func.sum(Project.output_duration_seconds), 0),
        func.count(Project.id),
    ).where(Project.user_id == user_id, Project.completed_at >= start,
            Project.output_duration_seconds.is_not(None))
    if exclude_project_id:
        project_stmt = project_stmt.where(Project.id != exclude_project_id)
    project_totals = (await session.execute(project_stmt)).first()
    completed_project_seconds = int(float(project_totals[0] or 0))
    completed_project_count = int(project_totals[1] or 0)

    # A monthly allowance is spent month by month: a plan that was generated but
    # never started belongs to the month it was created in, otherwise an
    # abandoned `awaiting_approval`/`approved` production reserves seconds in
    # every later month too and permanently blocks new plans. A production that
    # is actually executing keeps counting wherever it started, since it is
    # consuming this month's allowance right now.
    active_plan_stmt = select(ProductionPlanRecord).join(Production, Production.id == ProductionPlanRecord.production_id).where(
        Production.user_id == user_id,
        or_(
            Production.status.in_(_IN_FLIGHT_PRODUCTION_STATUSES),
            and_(
                Production.status.in_(("awaiting_approval", "approved")),
                Production.created_at >= start,
            ),
        ),
    )
    if exclude_project_id:
        active_plan_stmt = active_plan_stmt.where(Production.project_id != exclude_project_id)
    # `plan_json` is application-shaped, so project only that column instead of
    # hydrating the whole plan row for an analytics sum.
    active_plan_stmt = active_plan_stmt.with_only_columns(ProductionPlanRecord.plan_json)
    active_plans = (await session.execute(active_plan_stmt)).scalars().all()
    reserved_project_seconds = sum(int((plan_json or {}).get("duration_seconds", 0) or 0) for plan_json in active_plans)
    active = (await session.execute(
        select(func.count(Generation.id)).where(
            Generation.user_id == user_id,
            Generation.status.in_(("queued", "reserving_credits", "processing", "postprocessing")),
        )
    )).scalar_one()
    used = int(float(standalone[0] or 0)) + completed_project_seconds + reserved_project_seconds
    return {"period_start": start.isoformat(), "video_seconds_used": used,
            "generations_counted": int(standalone[1] or 0) + completed_project_count,
            "active_generations": int(active), "reserved_project_seconds": reserved_project_seconds}


async def enforce_generation_entitlement(
    session: AsyncSession, user_id: str, duration_seconds: int | None, *,
    model: dict | None = None, enforce_plan_concurrency: bool = True,
) -> dict:
    """Gate a single generation on plan *quality*, not on monthly seconds.

    Kept for the standalone /generations endpoints and as a per-job safety net
    inside production scene submission. A user with enough credits is never
    blocked by an exhausted monthly video allowance.
    """
    entitlement = await get_user_entitlement(session, user_id)
    duration = max(1, int(duration_seconds or 5))
    if duration > entitlement["max_project_duration_seconds"]:
        from app.monitoring.metrics import entitlement_block_total
        entitlement_block_total.labels(entitlement["plan_key"], "max_duration").inc()
        raise EntitlementDenied(
            f"Your {entitlement['label']} plan supports up to {entitlement['max_project_duration_seconds']} seconds per generation.",
            details={"plan_key": entitlement["plan_key"], "limit": entitlement["max_project_duration_seconds"], "requested_seconds": duration, "upgrade_required": True},
        )
    if model is not None:
        required_plan = required_plan_for_model(model)
        if required_plan and not has_premium_model_access(entitlement):
            from app.monitoring.metrics import entitlement_block_total
            entitlement_block_total.labels(entitlement["plan_key"], "premium_model").inc()
            raise EntitlementDenied(
                f"{model['name']} is a premium model included with the Creator and Studio plans.",
                details={"plan_key": entitlement["plan_key"], "model_id": model["id"], "required_plan": required_plan, "upgrade_required": True},
            )
    # Production scene jobs are paced by the DAG and the production-level
    # concurrency guard; applying the per-user limit here as well would make a
    # multi-scene production reject its own parallel scenes.
    if enforce_plan_concurrency:
        active = await _count_active_generations(session, user_id)
        if active >= entitlement["max_concurrent_generations"]:
            from app.monitoring.metrics import entitlement_block_total
            entitlement_block_total.labels(entitlement["plan_key"], "concurrent_generations").inc()
            raise EntitlementDenied(
                f"Your {entitlement['label']} plan allows {entitlement['max_concurrent_generations']} active generation(s) at a time.",
                details={"plan_key": entitlement["plan_key"], "limit": entitlement["max_concurrent_generations"], "active": active, "upgrade_required": True},
            )
    return {"entitlement": entitlement}


async def enforce_project_entitlement(session: AsyncSession, user_id: str, duration_seconds: int, *, exclude_project_id: str | None = None) -> dict:
    """Per-item plan cap (how long one movie may be).

    `exclude_project_id` is accepted for the existing call sites; monthly
    allowance accounting is analytics-only now, so there is nothing to
    exclude from a block.
    """
    entitlement = await get_user_entitlement(session, user_id)
    if int(duration_seconds) > entitlement["max_project_duration_seconds"]:
        from app.monitoring.metrics import entitlement_block_total
        entitlement_block_total.labels(entitlement["plan_key"], "max_project_duration").inc()
        raise EntitlementDenied(
            f"Your {entitlement['label']} plan supports movies up to {entitlement['max_project_duration_seconds']} seconds.",
            details={"plan_key": entitlement["plan_key"], "limit": entitlement["max_project_duration_seconds"], "requested_seconds": int(duration_seconds), "upgrade_required": True},
        )
    return {"entitlement": entitlement}


async def require_plan_feature(session: AsyncSession, user_id: str, feature: str) -> dict:
    entitlement = await get_user_entitlement(session, user_id)
    if feature not in entitlement.get("features", []):
        from app.monitoring.metrics import entitlement_block_total
        entitlement_block_total.labels(entitlement["plan_key"], feature).inc()
        raise EntitlementDenied(
            f"{feature.replace('_', ' ').capitalize()} is not included in your {entitlement['label']} plan.",
            details={"plan_key": entitlement["plan_key"], "feature": feature, "upgrade_required": True},
        )
    return entitlement


async def enforce_production_concurrency(session: AsyncSession, user_id: str, production_id: str) -> dict:
    entitlement = await get_user_entitlement(session, user_id)
    active = (await session.execute(
        select(func.count(Production.id)).where(
            Production.user_id == user_id, Production.id != production_id,
            Production.status.in_(("queued", "running", "paused")),
        )
    )).scalar_one()
    if int(active) >= entitlement["max_concurrent_generations"]:
        from app.monitoring.metrics import entitlement_block_total
        entitlement_block_total.labels(entitlement["plan_key"], "concurrent_productions").inc()
        raise EntitlementDenied(
            f"Your {entitlement['label']} plan allows {entitlement['max_concurrent_generations']} active production(s) at a time.",
            details={"plan_key": entitlement["plan_key"], "limit": entitlement["max_concurrent_generations"], "active_productions": int(active), "upgrade_required": True},
        )
    return {"entitlement": entitlement, "active_productions": int(active)}
