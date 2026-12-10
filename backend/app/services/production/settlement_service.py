"""Partial-production holds, user choice, and case-linked exact-once refunds."""
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.credit import CreditTransaction
from app.models.generation import Generation
from app.models.production import Production
from app.models.production_budget import ProductionBudget
from app.models.production_settlement import ProductionSettlementCase, ProductionSettlementEvent
from app.models.production_task import ProductionTask
from app.models.project import Shot
from app.services.credits.service import CreditService
from app.services.production.budget_service import ProductionBudgetService


def can_retry_full_refund(*, status: str, user_decision: str | None, accepted_by: str | None) -> bool:
    return (
        status in {"escalated", "in_review"}
        and user_decision in {"full_refund", "automatic_full_refund_after_expiry"}
        and (status != "in_review" or bool(accepted_by))
    )


async def _set_session_scope(session: AsyncSession, *, user_id: str | None, system: bool) -> None:
    await session.execute(
        text("SELECT set_config('app.is_system_context', :is_system, true)"),
        {"is_system": "true" if system else "false"},
    )
    await session.execute(
        text("SELECT set_config('app.current_user_id', :user_id, true)"),
        {"user_id": user_id or ""},
    )


def _add_event(
    session: AsyncSession, case: ProductionSettlementCase, *, actor_id: str,
    actor_role: str, action: str, details: dict | None = None,
) -> None:
    session.add(ProductionSettlementEvent(
        id="pse_" + uuid4().hex,
        case_id=case.id,
        user_id=case.user_id,
        actor_id=actor_id,
        actor_role=actor_role,
        action=action,
        details_json=details or {},
    ))


async def open_partial_settlement_case(
    session: AsyncSession, *, production_id: str,
) -> ProductionSettlementCase | None:
    """Persist a refund-only prompt when usable scene outputs survived failure.

    This code deliberately does not derive a partial price from the production
    total. There is no published per-scene catalog in V2 yet, so the offer
    carries the accepted total as evidence and gives the user the approved full
    refund path only.
    """
    production = (await session.execute(
        select(Production).where(Production.id == production_id).with_for_update()
    )).scalar_one_or_none()
    if not production:
        return None
    existing = (await session.execute(
        select(ProductionSettlementCase).where(
            ProductionSettlementCase.production_id == production_id,
        ).with_for_update()
    )).scalar_one_or_none()
    if existing:
        return existing

    failed_tasks = (await session.execute(
        select(ProductionTask).where(
            ProductionTask.production_id == production_id,
            ProductionTask.status == "failed",
        ).order_by(ProductionTask.scene_number.asc().nulls_last(), ProductionTask.type.asc())
    )).scalars().all()
    if not failed_tasks:
        return None

    rows = (await session.execute(
        select(
            ProductionBudget.estimated_credits,
            Generation.id,
            Generation.status,
            Generation.project_id,
            Generation.shot_id,
            Generation.output_s3_key,
            Generation.credits_reserved,
            Generation.credits_charged,
            Shot.scene_number,
        )
        .select_from(ProductionBudget)
        .outerjoin(Generation, Generation.production_id == ProductionBudget.production_id)
        .outerjoin(Shot, Shot.id == Generation.shot_id)
        .where(ProductionBudget.production_id == production_id)
    )).all()
    if not rows:
        return None
    original_quote = max(0, int(rows[0].estimated_credits or 0))
    charge_snapshot = [
        {"generation_id": row.id, "credits": int(row.credits_charged)}
        for row in rows
        if row.id and int(row.credits_charged or 0) > 0
    ]
    charged_credits = sum(item["credits"] for item in charge_snapshot)
    usable_outputs = [
        {
            "generation_id": row.id,
            "shot_id": row.shot_id,
            "scene_number": row.scene_number,
            "object_key": row.output_s3_key,
            "verification": "output_key_persisted; object availability not rechecked",
        }
        for row in rows
        if row.id and row.status == "completed" and row.shot_id and row.output_s3_key
    ]
    if charged_credits <= 0 or not usable_outputs:
        return None

    failed_scenes = [
        {
            "task_id": task.id,
            "type": task.type,
            "scene_number": task.scene_number,
            "reason": task.error or "The production task failed.",
        }
        for task in failed_tasks
    ]
    now = datetime.now(UTC)
    case = ProductionSettlementCase(
        id="pscase_" + uuid4().hex,
        production_id=production.id,
        project_id=production.project_id,
        user_id=production.user_id,
        status="awaiting_user_choice",
        reason="Some production work failed after scene outputs were saved.",
        original_quote_credits=original_quote,
        charged_credits=charged_credits,
        charge_snapshot_json=charge_snapshot,
        usable_outputs_json=usable_outputs,
        failed_scenes_json=failed_scenes,
        quote_snapshot_json={
            "accepted_total_credits": original_quote,
            "price_catalog_version": None,
            "partial_quote_available": False,
            "unavailable_reason": "No published per-scene price catalog is configured.",
        },
        prompt_saved_at=now,
        response_deadline=now + timedelta(days=7),
    )
    session.add(case)
    await session.flush()
    _add_event(
        session, case, actor_id="system", actor_role="system",
        action="refund_only_prompt_saved",
        details={
            "original_quote_credits": original_quote,
            "charged_credits_held": charged_credits,
            "usable_scene_count": len(usable_outputs),
            "partial_quote_available": False,
            "deadline": case.response_deadline.isoformat(),
        },
    )
    return case


async def request_full_refund(
    session: AsyncSession, *, case_id: str, user_id: str,
) -> ProductionSettlementCase:
    """Persist the user's refund choice before attempting ledger settlement."""
    await _set_session_scope(session, user_id=user_id, system=False)
    case = (await session.execute(
        select(ProductionSettlementCase).where(
            ProductionSettlementCase.id == case_id,
            ProductionSettlementCase.user_id == user_id,
        ).with_for_update()
    )).scalar_one_or_none()
    if not case:
        raise LookupError("Settlement case not found")
    if case.status == "settled":
        return case
    if case.status == "refund_processing":
        # A repeated click must not bypass the scheduled retry/backoff policy.
        return case
    if case.status not in {"awaiting_user_choice", "open", "in_review", "waiting_for_evidence"}:
        raise ValueError(f"Settlement case cannot accept a refund choice from state {case.status}")
    now = datetime.now(UTC)
    case.status = "refund_processing"
    case.user_decision = "full_refund"
    case.user_decision_at = now
    case.refund_started_at = now
    case.refund_attempts = 1
    # This timestamp is durable runnable intent if the process dies after this
    # commit but before the first ledger settlement transaction begins.
    case.next_refund_retry_at = now
    case.last_refund_error = None
    _add_event(
        session, case, actor_id=user_id, actor_role="user", action="full_refund_requested",
        details={"credits_to_refund": case.charged_credits},
    )
    await session.commit()

    try:
        return await settle_full_refund(session, case_id=case_id, user_id=user_id)
    except Exception as exc:  # noqa: BLE001 - keep the choice durable; scheduler retries it
        await _record_refund_failure(session, case_id=case_id, user_id=user_id, error=exc)
        await _set_session_scope(session, user_id=user_id, system=False)
        return (await session.execute(
            select(ProductionSettlementCase).where(
                ProductionSettlementCase.id == case_id,
                ProductionSettlementCase.user_id == user_id,
            )
        )).scalar_one()


async def settle_full_refund(
    session: AsyncSession, *, case_id: str, user_id: str | None = None, system: bool = False,
) -> ProductionSettlementCase:
    """Apply all case-linked reversals and the case state in one DB transaction."""
    await _set_session_scope(session, user_id=user_id, system=system)
    statement = select(ProductionSettlementCase).where(ProductionSettlementCase.id == case_id)
    if not system:
        statement = statement.where(ProductionSettlementCase.user_id == user_id)
    case = (await session.execute(statement.with_for_update())).scalar_one_or_none()
    if not case:
        raise LookupError("Settlement case not found")
    if case.status == "settled":
        return case
    if case.status != "refund_processing":
        raise ValueError("The settlement case has no persisted refund decision")

    generation_ids = [item["generation_id"] for item in case.charge_snapshot_json]
    # Corrections and settlement refunds lock the original reservation first.
    # Keep that order before locking generations to avoid a lock inversion.
    if generation_ids:
        await session.execute(
            select(CreditTransaction)
            .where(
                CreditTransaction.generation_id.in_(generation_ids),
                CreditTransaction.user_id == case.user_id,
                CreditTransaction.type == "generation_reservation",
            )
            .order_by(CreditTransaction.id)
            .with_for_update()
        )
    generations = (await session.execute(
        select(Generation).where(Generation.id.in_(generation_ids)).with_for_update()
    )).scalars().all() if generation_ids else []
    by_id = {generation.id: generation for generation in generations}
    credit_service = CreditService(session)
    budget_service = ProductionBudgetService(session)
    refunded = 0
    for item in case.charge_snapshot_json:
        generation_id = item["generation_id"]
        amount = int(item["credits"])
        generation = by_id.get(generation_id)
        if (
            generation is None
            or generation.user_id != case.user_id
            or generation.production_id != case.production_id
            or int(generation.credits_charged) != amount
        ):
            raise ValueError("The case charge snapshot no longer matches the production ledger")
        await credit_service.refund_settlement_charge_once(
            case.user_id, generation_id, case.id, amount,
        )
        await budget_service.record_settlement_refund(
            case.production_id, case_id=case.id, generation_id=generation_id, amount=amount,
        )
        refunded += amount

    if refunded != case.charged_credits:
        raise ValueError("The refund total does not match the persisted settlement case")
    case.refund_credits = refunded
    case.status = "settled"
    case.settled_at = datetime.now(UTC)
    case.next_refund_retry_at = None
    case.last_refund_error = None
    _add_event(
        session, case, actor_id="system", actor_role="system", action="full_refund_settled",
        details={"credits_refunded": refunded, "generation_ids": generation_ids},
    )
    await session.commit()
    return case


async def _record_refund_failure(
    session: AsyncSession, *, case_id: str, user_id: str | None, error: Exception,
) -> None:
    await session.rollback()
    await _set_session_scope(session, user_id=user_id, system=user_id is None)
    statement = select(ProductionSettlementCase).where(ProductionSettlementCase.id == case_id)
    if user_id is not None:
        statement = statement.where(ProductionSettlementCase.user_id == user_id)
    case = (await session.execute(statement.with_for_update())).scalar_one_or_none()
    if not case or case.status != "refund_processing":
        return
    now = datetime.now(UTC)
    case.last_refund_error = type(error).__name__
    started = case.refund_started_at or now
    elapsed = now - started
    if elapsed >= timedelta(minutes=15):
        case.status = "escalated"
        case.escalated_at = now
        case.next_refund_retry_at = None
        _add_event(
            session, case, actor_id="system", actor_role="system", action="refund_escalated",
            details={"attempts": case.refund_attempts, "error_type": type(error).__name__},
        )
    else:
        delay_minutes = {1: 1, 2: 3, 3: 7}.get(case.refund_attempts, 0)
        case.next_refund_retry_at = started + timedelta(minutes=15) if delay_minutes == 0 else now + timedelta(minutes=delay_minutes)
        _add_event(
            session, case, actor_id="system", actor_role="system", action="refund_attempt_failed",
            details={
                "attempt": case.refund_attempts,
                "next_retry_at": case.next_refund_retry_at.isoformat(),
                "error_type": type(error).__name__,
            },
        )
    await session.commit()
