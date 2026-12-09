"""Regression: monthly video-seconds accounting is analytics-only.

Observed in production data (2026-11): a Free user whose productions created
on 2026-10-24 were still `approved` (approved plan, generation never started)
consumed the whole 120-second monthly allowance. `get_monthly_usage` counted
plan reservations by production status only, with no month window, so the
October reservations could never expire and every new plan was rejected with
PLAN_ENTITLEMENT_REQUIRED no matter how many credits the user had.

The product contract is now credit-first: credits pay for generation, so the
monthly seconds report never blocks a request. The month window still matters
because an abandoned plan should not inflate the current month's analytics,
while a production that is actually executing keeps counting wherever it
started. The only plan gate left is the per-item duration cap.
"""
from datetime import datetime, timedelta, timezone

import pytest

from app.models.production import Production
from app.models.production_plan import ProductionPlanRecord
from app.models.project import Project
from app.services.entitlements import (
    EntitlementDenied,
    enforce_project_entitlement,
    get_monthly_usage,
    get_user_entitlement,
)
from .conftest import new_id

pytestmark = pytest.mark.integration


def _month_start() -> datetime:
    now = datetime.now(timezone.utc)
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


async def _project_with_plan(session, user_id: str, *, duration_seconds: int, status: str, created_at: datetime) -> None:
    project = Project(
        id=new_id("proj"), user_id=user_id, title="Reservation window", status="generating",
        aspect_ratio="16:9", resolution="1080p", created_at=created_at, updated_at=created_at,
    )
    session.add(project)
    await session.flush()  # project <-> production reference each other, so insert project first
    production = Production(
        id=new_id("prod"), project_id=project.id, user_id=user_id, status=status,
        planning_status=status, execution_status="draft", production_type="movie",
        created_at=created_at, updated_at=created_at,
    )
    session.add(production)
    await session.flush()
    session.add(ProductionPlanRecord(
        id=new_id("pplan"), production_id=production.id, project_id=project.id, user_id=user_id,
        version=1, status="approved", plan_json={"duration_seconds": duration_seconds},
        created_at=created_at, updated_at=created_at,
    ))
    project.current_production_id = production.id
    await session.flush()


@pytest.mark.asyncio
async def test_unstarted_plan_from_previous_month_does_not_inflate_this_month(db_session, as_system):
    await as_system(db_session)
    user_id = new_id("user")
    last_month = _month_start() - timedelta(days=1)
    monthly_limit = (await get_user_entitlement(db_session, user_id))["monthly_video_seconds"]

    await _project_with_plan(
        db_session, user_id, duration_seconds=monthly_limit, status="approved", created_at=last_month,
    )

    usage = await get_monthly_usage(db_session, user_id)
    assert usage["reserved_project_seconds"] == 0

    # Credit-first: an old unstarted plan never blocks new paid work.
    await enforce_project_entitlement(db_session, user_id, monthly_limit)


@pytest.mark.asyncio
async def test_executing_production_from_previous_month_still_counts_in_analytics(db_session, as_system):
    await as_system(db_session)
    user_id = new_id("user")
    last_month = _month_start() - timedelta(days=1)
    monthly_limit = (await get_user_entitlement(db_session, user_id))["monthly_video_seconds"]
    half = monthly_limit // 2

    await _project_with_plan(
        db_session, user_id, duration_seconds=half, status="running", created_at=last_month,
    )

    usage = await get_monthly_usage(db_session, user_id)
    assert usage["reserved_project_seconds"] == half

    # Analytics-only: the in-flight seconds do not gate a credit-funded request.
    await enforce_project_entitlement(db_session, user_id, 5)
    # The per-item duration cap is still enforced.
    with pytest.raises(EntitlementDenied):
        await enforce_project_entitlement(
            db_session, user_id,
            (await get_user_entitlement(db_session, user_id))["max_project_duration_seconds"] + 1,
        )


@pytest.mark.asyncio
async def test_unstarted_plan_from_this_month_still_counts_in_analytics(db_session, as_system):
    await as_system(db_session)
    user_id = new_id("user")
    monthly_limit = (await get_user_entitlement(db_session, user_id))["monthly_video_seconds"]

    await _project_with_plan(
        db_session, user_id, duration_seconds=monthly_limit, status="awaiting_approval",
        created_at=datetime.now(timezone.utc),
    )

    usage = await get_monthly_usage(db_session, user_id)
    assert usage["reserved_project_seconds"] == monthly_limit

    # Credit-first: exhausting the reported allowance does not block a user
    # who can pay; only the per-item cap can reject this request.
    await enforce_project_entitlement(db_session, user_id, 5)
