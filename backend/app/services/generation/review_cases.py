"""Lifecycle helpers for durable provider and cancellation review cases."""
from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.admin_review import AdminReviewCase, AdminReviewEvent


async def resolve_cancellation_review_case(
    session: AsyncSession, generation_id: str, *, case_id: str | None, decision: str, evidence: dict,
) -> None:
    if not case_id:
        return
    case = (await session.execute(
        select(AdminReviewCase).where(
            AdminReviewCase.id == case_id,
            AdminReviewCase.generation_id == generation_id,
            AdminReviewCase.reason == "cancellation_unresolved",
        ).with_for_update().execution_options(populate_existing=True)
    )).scalar_one_or_none()
    if not case or case.status in {"resolved", "closed"}:
        return
    now = datetime.now(UTC)
    case.status = "resolved"
    case.decision = decision
    case.decision_reason = "Resolved from the authoritative generation outcome."
    case.resolved_by = "system"
    case.resolved_at = now
    case.evidence_json = {**(case.evidence_json or {}), "resolution": evidence}
    session.add(AdminReviewEvent(
        id="revent_" + uuid4().hex,
        case_id=case.id,
        actor_id="system",
        actor_role="system",
        action="cancellation_review_resolved",
        details_json={"decision": decision, **evidence},
    ))
