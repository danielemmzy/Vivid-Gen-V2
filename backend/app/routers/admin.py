"""Admin/support tooling, gated by `require_role` rather than plain
`current_user_id` — this is the concrete piece of the "no real RBAC"
finding from the architecture review. Every route here is something an
ordinary user must never be able to call, and every route uses
`system_db_session` (not `db_session`) because an admin adjusting another
user's credits is, by definition, a cross-user operation that RLS's
ownership policy would otherwise block — see the RLS migration's
`app.is_system_context` bypass, which exists specifically for cases like
this, not as a general escape hatch.
"""
import asyncio
import logging
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import fal_client
from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.constants import GenerationStatus, ModerationVerdict
from app.core.exceptions import IdempotencyConflictError, InvalidGenerationParamsError
from app.dependencies import require_role, system_db_session
from app.models.admin_review import AdminReviewCase, AdminReviewEvent
from app.models.ai_model import AIModel
from app.models.credit_correction import CreditCorrectionCase, CreditCorrectionEvent
from app.models.generation import Generation
from app.models.generation_attempt import GenerationAttempt
from app.models.production_settlement import ProductionSettlementCase, ProductionSettlementEvent
from app.models.user_entitlement import UserEntitlement
from app.repository.generations import GenerationRepository
from app.services.admin.provider_outcome_evidence import has_verified_provider_outcome
from app.services.admin.review_cursor import decode_review_cursor, encode_review_cursor
from app.services.admin.review_history import (
    evidence_event_id,
    evidence_event_matches,
    serialize_admin_history,
)
from app.services.credits.corrections import CreditCorrectionService
from app.services.credits.service import CreditService
from app.services.entitlements import PLAN_CATALOG
from app.services.providers.fal.status import (
    FalRequestIdentityError,
    FalStatusNormalizationError,
    normalize_fal_status,
)

router = APIRouter(prefix="/admin", tags=["admin"])
logger = logging.getLogger(__name__)


class ReviewActionRequest(BaseModel):
    action: str = Field(min_length=8, max_length=1000)


class ReviewEvidenceRequest(BaseModel):
    evidence_type: str = Field(min_length=1, max_length=64)
    note: str = Field(min_length=1, max_length=2000)


class ResolveReviewRequest(BaseModel):
    decision: str = Field(pattern=r"^(provider_not_accepted|provider_accepted|provider_failed)$")
    reason: str = Field(min_length=12, max_length=2000)
    provider_request_id: str | None = Field(default=None, min_length=1, max_length=255)


def _fal_status_observation(status, *, expected_request_id: str) -> tuple[str, str]:
    """Map native Fal status classes to safe evidence bound to one request."""
    try:
        observation = normalize_fal_status(status, expected_request_id=expected_request_id)
    except FalRequestIdentityError as exc:
        raise InvalidGenerationParamsError(
            "Fal returned a status for a different provider request; the case remains unchanged",
            details={"code": "PROVIDER_REQUEST_ID_MISMATCH"},
        ) from exc
    except FalStatusNormalizationError as exc:
        raise InvalidGenerationParamsError(
            "Provider returned an unsupported status; the outcome remains under review",
            details={"code": "UNSUPPORTED_PROVIDER_STATUS"},
        ) from exc
    return observation.status, observation.outcome


async def _current_provider_attempt(session: AsyncSession, generation_id: str):
    return (
        await session.execute(
            select(GenerationAttempt)
            .where(GenerationAttempt.generation_id == generation_id)
            .order_by(GenerationAttempt.attempt_number.desc())
            .limit(1)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()


def _attempt_matches_provider_request(
    attempt: GenerationAttempt | None,
    *,
    model_id: str,
    provider_request_id: str,
) -> bool:
    return bool(
        attempt
        and attempt.status == "succeeded"
        and attempt.provider == "fal"
        and attempt.model_id == model_id
        and (attempt.response_metadata or {}).get("provider_request_id") == provider_request_id
    )


def _reviewable_provider_generation_state(generation: Generation | None) -> bool:
    return bool(
        generation
        and generation.status
        in {GenerationStatus.PROCESSING, GenerationStatus.CANCELLATION_REQUESTED}
    )


async def _lock_generation_then_review_case(
    session: AsyncSession, case_id: str,
) -> tuple[AdminReviewCase, Generation] | tuple[None, None]:
    """Lock a review's generation before its case and refresh both rows.

    The case's generation identity is immutable. Read it without a row lock,
    then follow the repository-wide generation -> review-case lock order and
    revalidate the relationship after both locks are held.
    """
    generation_id = (await session.execute(
        select(AdminReviewCase.generation_id).where(AdminReviewCase.id == case_id)
    )).scalar_one_or_none()
    if generation_id is None:
        return None, None

    generation = (await session.execute(
        select(Generation)
        .where(Generation.id == generation_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )).scalar_one_or_none()
    if generation is None:
        return None, None

    case = (await session.execute(
        select(AdminReviewCase)
        .where(AdminReviewCase.id == case_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )).scalar_one_or_none()
    if case is None or case.generation_id != generation.id:
        return None, None
    return case, generation


@router.post(
    "/review-cases/{case_id}/observe-provider",
    dependencies=[Depends(require_role("admin"))],
)
async def observe_review_case_provider_status(
    case_id: str,
    principal=Depends(require_role("admin")),
    session: AsyncSession = Depends(system_db_session),
):
    """Query Fal's authenticated status API for the exact uncertain request.

    This records evidence only. It never charges, refunds, retries, or changes
    generation state; an administrator must still make an audited decision.
    """
    if settings.generation_provider != "fal" or not settings.fal_key:
        raise HTTPException(
            status_code=503,
            detail="Authenticated Fal reconciliation is unavailable",
        )

    case = (await session.execute(
        select(AdminReviewCase).where(AdminReviewCase.id == case_id)
    )).scalar_one_or_none()
    if not case:
        raise InvalidGenerationParamsError("Review case not found", details={"case_id": case_id})
    if case.status not in ("open", "in_review", "escalated"):
        raise InvalidGenerationParamsError(
            "Review case is no longer awaiting provider reconciliation"
        )
    generation = (await session.execute(
        select(Generation).where(Generation.id == case.generation_id)
    )).scalar_one_or_none()
    if not _reviewable_provider_generation_state(generation):
        raise InvalidGenerationParamsError(
            "Generation is no longer awaiting outcome review"
        )
    model = await session.get(AIModel, generation.model_id)
    if not model or model.provider != "fal":
        raise InvalidGenerationParamsError("The generation is not linked to a Fal model")
    attempt = await _current_provider_attempt(session, generation.id)
    provider_model_id = model.provider_model_id
    reconciliation = (generation.metadata_json or {}).get("reconciliation") or {}
    evidence_request_id = (
        case.evidence_json.get("provider_request_id")
        if isinstance(case.evidence_json, dict)
        else None
    )
    recorded_ids = {
        value for value in (
            evidence_request_id,
            generation.provider_request_id,
            reconciliation.get("provider_request_id"),
        ) if value
    }
    if (
        case.provider != "fal"
        or reconciliation.get("status") != "required" or len(recorded_ids) != 1
    ):
        raise InvalidGenerationParamsError(
            "A consistent Fal request identity is required before provider reconciliation",
            details={"code": "PROVIDER_REQUEST_IDENTITY_UNVERIFIED"},
        )
    provider_request_id = recorded_ids.pop()
    if not _attempt_matches_provider_request(
        attempt,
        model_id=generation.model_id,
        provider_request_id=provider_request_id,
    ):
        raise InvalidGenerationParamsError(
            "The current Fal attempt is not verified for this generation",
            details={"code": "CURRENT_PROVIDER_ATTEMPT_UNVERIFIED"},
        )
    attempt_id = attempt.id
    attempt_number = attempt.attempt_number
    model_id = generation.model_id

    # End the read transaction before waiting on the provider. No database row
    # lock is held across the network call.
    await session.commit()
    try:
        provider_status = await asyncio.to_thread(
            fal_client.status, provider_model_id, provider_request_id, with_logs=False,
        )
    except Exception as exc:  # provider/network detail is staff-only; do not return it
        logger.warning("admin_fal_status_observation_failed", extra={"case_id": case_id})
        raise HTTPException(
            status_code=503,
            detail=(
                "Fal status could not be verified; credits remain held and the case is unchanged"
            ),
        ) from exc

    status_name, outcome = _fal_status_observation(
        provider_status, expected_request_id=provider_request_id,
    )

    await session.execute(text("SELECT set_config('app.is_system_context', 'true', true)"))
    case, generation = await _lock_generation_then_review_case(session, case_id)
    current_model = None
    if generation:
        current_model = (await session.execute(
            select(AIModel)
            .where(AIModel.id == model_id)
            .execution_options(populate_existing=True)
        )).scalar_one_or_none()
    if (
        not case or case.status not in ("open", "in_review", "escalated")
        or not _reviewable_provider_generation_state(generation)
        or not current_model or current_model.provider != "fal"
        or current_model.provider_model_id != provider_model_id
        or generation.model_id != model_id
        or generation.provider_request_id not in (None, provider_request_id)
        or case.provider != "fal"
        or (case.evidence_json or {}).get("provider_request_id") != provider_request_id
        or ((generation.metadata_json or {}).get("reconciliation") or {}).get("status")
        != "required"
    ):
        raise InvalidGenerationParamsError(
            "The review case changed during provider reconciliation; no evidence was recorded",
            details={"code": "REVIEW_CASE_CHANGED"},
        )

    current_attempt = await _current_provider_attempt(session, generation.id)
    if (
        not current_attempt
        or current_attempt.id != attempt_id
        or current_attempt.attempt_number != attempt_number
        or not _attempt_matches_provider_request(
            current_attempt,
            model_id=generation.model_id,
            provider_request_id=provider_request_id,
        )
    ):
        raise InvalidGenerationParamsError(
            "The provider attempt changed during reconciliation; no evidence was recorded",
            details={"code": "PROVIDER_ATTEMPT_CHANGED"},
        )

    observed_at = datetime.now(UTC)
    observation = {
        "verification": "provider_adapter_authenticated",
        "provider": "fal",
        "provider_request_id": provider_request_id,
        "model_id": model_id,
        "provider_model_id": provider_model_id,
        "attempt_id": attempt_id,
        "attempt_number": attempt_number,
        "outcome": outcome,
        "source": "fal_client.status",
    }
    case.evidence_json = {
        **(case.evidence_json or {}),
        "verified_provider_observation": observation,
    }
    session.add(AdminReviewEvent(
        id="revent_" + uuid4().hex,
        case_id=case.id,
        actor_id=principal.user_id,
        actor_role=principal.role,
        action="provider_status_observed",
        details_json={
            "provider": "fal",
            "provider_request_id": provider_request_id,
            "model_id": model_id,
            "status": status_name,
            "outcome": outcome,
            "observed_at": observed_at.isoformat(),
        },
    ))
    await session.commit()
    return {
        "case_id": case.id,
        "provider": "fal",
        "provider_request_id": provider_request_id,
        "model_id": model_id,
        "outcome": outcome,
        "resolution_eligible": outcome in {"accepted", "processing"},
        "observed_at": observed_at.isoformat(),
    }


@router.get("/review-cases", dependencies=[Depends(require_role("admin", "support", "operator"))])
async def list_review_cases(
    status: str | None = Query(default="open", pattern=r"^(open|in_review|resolved|escalated)$"),
    limit: int = Query(default=50, ge=1, le=200),
    cursor: str | None = Query(default=None, max_length=512),
    q: str | None = Query(default=None, max_length=128),
    session: AsyncSession = Depends(system_db_session),
):
    stmt = select(AdminReviewCase)
    if status:
        stmt = stmt.where(AdminReviewCase.status == status)
    query = q.strip() if q and q.strip() else None
    if query:
        escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{escaped}%"
        stmt = stmt.where(or_(
            AdminReviewCase.id.ilike(pattern, escape="\\"),
            AdminReviewCase.generation_id.ilike(pattern, escape="\\"),
            AdminReviewCase.user_id.ilike(pattern, escape="\\"),
            AdminReviewCase.provider.ilike(pattern, escape="\\"),
            AdminReviewCase.reason.ilike(pattern, escape="\\"),
        ))
    if cursor:
        detected_at, case_id = decode_review_cursor(cursor, status=status, query=query)
        stmt = stmt.where(or_(
            AdminReviewCase.detected_at > detected_at,
            (AdminReviewCase.detected_at == detected_at) & (AdminReviewCase.id > case_id),
        ))
    rows = (await session.execute(
        stmt.order_by(AdminReviewCase.detected_at.asc(), AdminReviewCase.id.asc()).limit(limit + 1)
    )).scalars().all()
    cases = rows[:limit]
    has_more = len(rows) > limit
    next_cursor = None
    if has_more and cases:
        next_cursor = encode_review_cursor(
            detected_at=cases[-1].detected_at,
            case_id=cases[-1].id,
            status=status,
            query=query,
        )
    events: list[AdminReviewEvent] = []
    if cases:
        events = (await session.execute(
            select(AdminReviewEvent)
            .where(AdminReviewEvent.case_id.in_([case.id for case in cases]))
            .order_by(AdminReviewEvent.created_at.asc())
        )).scalars().all()
    events_by_case = serialize_admin_history([case.id for case in cases], events)
    return {"cases": [{
        "id": case.id, "generation_id": case.generation_id, "user_id": case.user_id,
        "provider": case.provider, "status": case.status, "reason": case.reason,
        "evidence": case.evidence_json, "detected_at": case.detected_at.isoformat(),
        "accepted_by": case.accepted_by, "accepted_at": case.accepted_at.isoformat() if case.accepted_at else None,
        "initial_action": case.initial_action, "decision": case.decision,
        "events": events_by_case[case.id],
    } for case in cases], "next_cursor": next_cursor}


@router.post("/review-cases/{case_id}/accept", dependencies=[Depends(require_role("admin"))])
async def accept_review_case(
    case_id: str,
    body: ReviewActionRequest,
    principal=Depends(require_role("admin")),
    session: AsyncSession = Depends(system_db_session),
):
    case = (await session.execute(
        select(AdminReviewCase).where(AdminReviewCase.id == case_id).with_for_update()
    )).scalar_one_or_none()
    if not case:
        raise InvalidGenerationParamsError("Review case not found", details={"case_id": case_id})
    if case.status != "open":
        raise InvalidGenerationParamsError("Review case is not open", details={"status": case.status})
    case.status = "in_review"
    case.accepted_by = principal.user_id
    case.accepted_at = datetime.now(UTC)
    case.initial_action = body.action
    session.add(AdminReviewEvent(
        id="revent_" + uuid4().hex, case_id=case.id,
        actor_id=principal.user_id, actor_role=principal.role, action="review_started",
        details_json={"next_action": body.action},
    ))
    await session.commit()
    return {"case_id": case.id, "status": case.status, "accepted_by": case.accepted_by}


@router.post("/review-cases/{case_id}/evidence", dependencies=[Depends(require_role("admin", "support", "operator"))])
async def add_review_evidence(
    case_id: str,
    body: ReviewEvidenceRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal=Depends(require_role("admin", "support", "operator")),
    session: AsyncSession = Depends(system_db_session),
):
    try:
        event_id = evidence_event_id(idempotency_key or "")
    except ValueError as exc:
        raise InvalidGenerationParamsError(str(exc)) from exc
    evidence_type = body.evidence_type.strip()
    note = body.note.strip()
    if not evidence_type or not note:
        raise InvalidGenerationParamsError("Evidence type and note are required")
    case = (await session.execute(
        select(AdminReviewCase).where(AdminReviewCase.id == case_id).with_for_update()
    )).scalar_one_or_none()
    if not case:
        raise InvalidGenerationParamsError("Review case not found", details={"case_id": case_id})
    existing = await session.get(AdminReviewEvent, event_id)
    details = {"evidence_type": evidence_type, "note": note}
    if existing:
        if not evidence_event_matches(
            existing, case_id=case.id, actor_id=principal.user_id, details=details,
        ):
            raise IdempotencyConflictError("Idempotency-Key was already used with different evidence")
        return {"case_id": case.id, "evidence_recorded": True, "duplicate": True}
    if case.status == "resolved":
        raise InvalidGenerationParamsError("Resolved review cases are immutable")
    session.add(AdminReviewEvent(
        id=event_id, case_id=case.id,
        actor_id=principal.user_id, actor_role=principal.role, action="evidence_added",
        details_json=details,
    ))
    await session.commit()
    return {"case_id": case.id, "evidence_recorded": True, "duplicate": False}


@router.post("/review-cases/{case_id}/resolve", dependencies=[Depends(require_role("admin"))])
async def resolve_review_case(
    case_id: str,
    body: ResolveReviewRequest,
    principal=Depends(require_role("admin")),
    session: AsyncSession = Depends(system_db_session),
):
    case, generation = await _lock_generation_then_review_case(session, case_id)
    if not case:
        raise InvalidGenerationParamsError("Review case not found", details={"case_id": case_id})
    if case.status not in ("open", "in_review", "escalated"):
        raise InvalidGenerationParamsError("Review case is already resolved")
    if not _reviewable_provider_generation_state(generation):
        raise InvalidGenerationParamsError("Generation is no longer awaiting outcome review")
    model = await session.get(AIModel, generation.model_id)
    if not model or model.provider != "fal":
        raise InvalidGenerationParamsError("Generation is not linked to the observed Fal model")
    reconciliation = (generation.metadata_json or {}).get("reconciliation") or {}
    if reconciliation.get("status") != "required":
        raise InvalidGenerationParamsError("Generation is not marked as requiring outcome reconciliation")

    current_attempt = await _current_provider_attempt(session, generation.id)
    if not _attempt_matches_provider_request(
        current_attempt,
        model_id=generation.model_id,
        provider_request_id=body.provider_request_id or "",
    ):
        raise InvalidGenerationParamsError(
            "The recorded observation is not bound to the current provider attempt",
            details={"code": "CURRENT_PROVIDER_ATTEMPT_UNVERIFIED"},
        )

    if not has_verified_provider_outcome(
        case.evidence_json,
        decision=body.decision,
        provider_request_id=body.provider_request_id,
        model_id=generation.model_id,
        provider_model_id=model.provider_model_id,
        current_attempt_id=current_attempt.id,
        current_attempt_number=current_attempt.attempt_number,
    ):
        raise InvalidGenerationParamsError(
            "A verified provider observation bound to this request and model is required",
            details={"code": "VERIFIED_PROVIDER_EVIDENCE_REQUIRED"},
        )

    refund_amount = 0
    cancellation_dispatch_required = False
    if body.decision == "provider_not_accepted":
        dispatch_intent = (generation.metadata_json or {}).get("dispatch_intent") or {}
        if body.provider_request_id or generation.provider_request_id or dispatch_intent.get("provider_request_id"):
            raise InvalidGenerationParamsError("A recorded provider request ID conflicts with a not-accepted decision")
        refund_amount = int(generation.credits_reserved) - int(generation.credits_charged)
        if refund_amount <= 0:
            raise InvalidGenerationParamsError("No held generation credits remain to refund")
        await CreditService(session).refund(
            generation.user_id, generation.id, refund_amount,
            "Admin-confirmed provider submission was not accepted",
        )
        generation.status = GenerationStatus.REFUNDED
        generation.error_code = "PROVIDER_CONFIRMED_NOT_ACCEPTED"
        generation.failed_at = datetime.now(UTC)
    elif body.decision == "provider_failed":
        if not body.provider_request_id:
            raise InvalidGenerationParamsError("A confirmed provider request ID is required")
        if generation.provider_request_id != body.provider_request_id:
            raise InvalidGenerationParamsError("Provider request ID does not match the generation")
        refund_amount = int(generation.credits_reserved) - int(generation.credits_charged)
        if refund_amount <= 0:
            raise InvalidGenerationParamsError("No held generation credits remain to refund")
        await CreditService(session).refund(
            generation.user_id,
            generation.id,
            refund_amount,
            "Admin-confirmed provider failure; no usable result was delivered",
        )
        generation.status = GenerationStatus.REFUNDED
        generation.error_code = "PROVIDER_CONFIRMED_FAILED"
        generation.failed_at = datetime.now(UTC)
    else:
        if not body.provider_request_id:
            raise InvalidGenerationParamsError("A confirmed provider request ID is required")
        if generation.provider_request_id and generation.provider_request_id != body.provider_request_id:
            raise InvalidGenerationParamsError("Provider request ID does not match the generation")
        generation.provider_request_id = body.provider_request_id
        if generation.status == GenerationStatus.CANCELLATION_REQUESTED:
            cancellation = dict((generation.metadata_json or {}).get("cancellation") or {})
            cancellation.update(
                {
                    "status": cancellation.get("status") or "requested",
                    "provider_contacted": True,
                    "provider_request_id": body.provider_request_id,
                    "accepted_after_cancellation_request": True,
                }
            )
            generation.metadata_json = {
                **(generation.metadata_json or {}),
                "cancellation": cancellation,
            }
            cancellation_dispatch_required = True
        else:
            generation.status = GenerationStatus.PROCESSING
        generation.error_code = None
        generation.error_message = None

    generation.metadata_json = {
        **(generation.metadata_json or {}),
        "reconciliation": {
            **reconciliation,
            "status": "resolved",
            "decision": body.decision,
            "decision_reason": body.reason,
            "resolved_by": principal.user_id,
            "resolved_at": datetime.now(UTC).isoformat(),
            "provider_request_id": body.provider_request_id,
        },
    }
    case.status = "resolved"
    case.decision = body.decision
    case.decision_reason = body.reason
    case.resolved_by = principal.user_id
    case.resolved_at = datetime.now(UTC)
    case.evidence_json = {
        **(case.evidence_json or {}),
        "resolution_evidence": body.reason,
        "provider_request_id": body.provider_request_id,
    }
    session.add(AdminReviewEvent(
        id="revent_" + uuid4().hex, case_id=case.id,
        actor_id=principal.user_id, actor_role=principal.role, action="case_resolved",
        details_json={
            "decision": body.decision,
            "reason": body.reason,
            "provider_request_id": body.provider_request_id,
            "cancellation_preserved": cancellation_dispatch_required,
        },
    ))
    if body.decision in {"provider_not_accepted", "provider_failed"} and generation.production_id and refund_amount > 0:
        from app.services.production.budget_service import ProductionBudgetService
        await ProductionBudgetService(session).record_refund(
            generation.production_id, generation_id=generation.id, amount=refund_amount,
        )
    await session.commit()
    if cancellation_dispatch_required:
        from app.jobs.queue import enqueue_provider_cancellation

        try:
            await enqueue_provider_cancellation(generation.id)
        except Exception as exc:  # noqa: BLE001 - persisted cancellation remains retryable
            logger.warning(
                "admin_recovered_cancellation_enqueue_failed",
                extra={"generation_id": generation.id, "error_type": type(exc).__name__},
            )
            raise HTTPException(
                status_code=503,
                detail=(
                    "The cancellation remains active, but its provider request could not be "
                    "queued. Automatic recovery will retry; you can also retry cancellation from the generation."
                ),
            ) from exc
    return {"case_id": case.id, "generation_id": generation.id, "status": case.status, "decision": case.decision}


@router.get("/production-settlements", dependencies=[Depends(require_role("admin", "support", "operator"))])
async def list_production_settlements(
    status: str | None = Query(default=None, max_length=32),
    limit: int = Query(default=50, ge=1, le=200),
    session: AsyncSession = Depends(system_db_session),
):
    stmt = select(ProductionSettlementCase).order_by(ProductionSettlementCase.created_at.asc()).limit(limit)
    if status:
        stmt = stmt.where(ProductionSettlementCase.status == status)
    cases = (await session.execute(stmt)).scalars().all()
    events: list[ProductionSettlementEvent] = []
    if cases:
        events = (await session.execute(
            select(ProductionSettlementEvent)
            .where(ProductionSettlementEvent.case_id.in_([case.id for case in cases]))
            .order_by(ProductionSettlementEvent.created_at.asc())
        )).scalars().all()
    events_by_case = serialize_admin_history([case.id for case in cases], events)
    return {"cases": [{
        "id": case.id,
        "production_id": case.production_id,
        "project_id": case.project_id,
        "user_id": case.user_id,
        "status": case.status,
        "charged_credits": case.charged_credits,
        "refund_credits": case.refund_credits,
        "usable_outputs": [{
            "generation_id": item.get("generation_id"),
            "shot_id": item.get("shot_id"),
            "scene_number": item.get("scene_number"),
            "verification": item.get("verification"),
        } for item in (case.usable_outputs_json or [])],
        "failed_scenes": [{
            "scene_number": item.get("scene_number"),
            "type": item.get("type"),
            "reason": item.get("reason"),
        } for item in (case.failed_scenes_json or [])],
        "reason": case.reason,
        "response_deadline": case.response_deadline.isoformat(),
        "user_decision": case.user_decision,
        "accepted_by": case.accepted_by,
        "accepted_at": case.accepted_at.isoformat() if case.accepted_at else None,
        "escalated_at": case.escalated_at.isoformat() if case.escalated_at else None,
        "last_refund_error": case.last_refund_error,
        "events": events_by_case[case.id],
    } for case in cases]}


@router.post("/production-settlements/{case_id}/accept", dependencies=[Depends(require_role("admin"))])
async def accept_production_settlement_review(
    case_id: str,
    body: ReviewActionRequest,
    principal=Depends(require_role("admin")),
    session: AsyncSession = Depends(system_db_session),
):
    case = (await session.execute(
        select(ProductionSettlementCase).where(ProductionSettlementCase.id == case_id).with_for_update()
    )).scalar_one_or_none()
    if not case:
        raise InvalidGenerationParamsError("Settlement case not found", details={"case_id": case_id})
    if case.status not in {"escalated", "open", "in_review", "waiting_for_evidence"}:
        raise InvalidGenerationParamsError("Settlement case is not awaiting admin review", details={"status": case.status})
    now = datetime.now(UTC)
    case.status = "in_review"
    case.accepted_by = principal.user_id
    case.accepted_at = now
    case.initial_action = body.action
    session.add(ProductionSettlementEvent(
        id="pse_" + uuid4().hex, case_id=case.id, user_id=case.user_id,
        actor_id=principal.user_id, actor_role="admin", action="admin_review_started",
        details_json={"next_action": body.action},
    ))
    await session.commit()
    return {"case_id": case.id, "status": case.status, "accepted_by": case.accepted_by}


@router.post("/production-settlements/{case_id}/retry-refund", dependencies=[Depends(require_role("admin"))])
async def retry_production_settlement_refund(
    case_id: str,
    body: ReviewActionRequest,
    principal=Depends(require_role("admin")),
    session: AsyncSession = Depends(system_db_session),
):
    """Explicit, audited retry after automated attempts have escalated."""
    from app.services.production.settlement_service import (
        _add_event,
        _record_refund_failure,
        _set_session_scope,
        can_retry_full_refund,
        settle_full_refund,
    )
    case = (await session.execute(
        select(ProductionSettlementCase).where(ProductionSettlementCase.id == case_id).with_for_update()
    )).scalar_one_or_none()
    if not case:
        raise InvalidGenerationParamsError("Settlement case not found", details={"case_id": case_id})
    if not can_retry_full_refund(
        status=case.status, user_decision=case.user_decision, accepted_by=case.accepted_by,
    ):
        raise InvalidGenerationParamsError("Only an escalated or accepted full refund can be retried", details={"status": case.status})
    now = datetime.now(UTC)
    case.status = "refund_processing"
    case.refund_started_at = now
    case.refund_attempts = 1
    case.next_refund_retry_at = now
    case.last_refund_error = None
    case.escalated_at = None
    _add_event(
        session, case, actor_id=principal.user_id, actor_role="admin",
        action="admin_refund_retry_started",
        details={"next_action": body.action, "attempt": 1},
    )
    await session.commit()
    try:
        case = await settle_full_refund(session, case_id=case_id, system=True)
    except Exception as exc:  # noqa: BLE001 - preserve pending/escalated state for admin queue
        await _record_refund_failure(session, case_id=case_id, user_id=None, error=exc)
        await _set_session_scope(session, user_id=None, system=True)
        case = (await session.execute(
            select(ProductionSettlementCase).where(ProductionSettlementCase.id == case_id)
        )).scalar_one()
    return {"case_id": case.id, "status": case.status, "refund_credits": case.refund_credits}


class AdjustCreditsRequest(BaseModel):
    user_id: str = Field(min_length=1)
    amount: int = Field(description="Positive to grant, negative to deduct")
    reason: str = Field(min_length=1, max_length=500)


@router.post("/credits/adjust", dependencies=[Depends(require_role("admin"))])
async def adjust_credits(_body: AdjustCreditsRequest):
    """Reject the former one-step financial mutation path."""
    raise InvalidGenerationParamsError(
        "Immediate credit adjustments are disabled. Use the two-admin correction workflow.",
        details={"code": "TWO_ADMIN_CORRECTION_REQUIRED"},
    )


class CreditCorrectionRequest(BaseModel):
    source_transaction_id: str = Field(min_length=1, max_length=128)
    amount: int
    reason: str = Field(min_length=12, max_length=2000)


class CreditCorrectionRejection(BaseModel):
    reason: str = Field(min_length=12, max_length=2000)


@router.get("/credits/corrections", dependencies=[Depends(require_role("admin"))])
async def list_credit_corrections(
    status: str = Query(default="pending", pattern=r"^(pending|applied|rejected)$"),
    limit: int = Query(default=50, ge=1, le=200),
    session: AsyncSession = Depends(system_db_session),
):
    rows = (await session.execute(
        select(CreditCorrectionCase)
        .where(CreditCorrectionCase.status == status)
        .order_by(CreditCorrectionCase.requested_at.asc())
        .limit(limit)
    )).scalars().all()
    return {"corrections": [{
        "id": row.id,
        "user_id": row.user_id,
        "source_transaction_id": row.source_transaction_id,
        "amount": row.amount,
        "reason": row.reason,
        "status": row.status,
        "requested_by": row.requested_by,
        "requested_at": row.requested_at.isoformat(),
        "approved_by": row.approved_by,
        "approved_at": row.approved_at.isoformat() if row.approved_at else None,
        "applied_transaction_id": row.applied_transaction_id,
    } for row in rows]}


@router.get("/credits/corrections/{correction_id}/events", dependencies=[Depends(require_role("admin"))])
async def list_credit_correction_events(
    correction_id: str,
    session: AsyncSession = Depends(system_db_session),
):
    case = await session.get(CreditCorrectionCase, correction_id)
    if not case:
        raise InvalidGenerationParamsError("Credit correction was not found")
    events = (await session.execute(
        select(CreditCorrectionEvent)
        .where(CreditCorrectionEvent.correction_id == correction_id)
        .order_by(CreditCorrectionEvent.created_at.asc())
    )).scalars().all()
    return {"events": [{
        "actor_id": event.actor_id,
        "actor_role": event.actor_role,
        "action": event.action,
        "details": event.details_json,
        "created_at": event.created_at.isoformat(),
    } for event in events]}


@router.post("/credits/corrections", status_code=201, dependencies=[Depends(require_role("admin"))])
async def request_credit_correction(
    body: CreditCorrectionRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal=Depends(require_role("admin")),
    session: AsyncSession = Depends(system_db_session),
):
    case, created = await CreditCorrectionService(session).request(
        source_transaction_id=body.source_transaction_id,
        amount=body.amount,
        reason=body.reason,
        requester_id=principal.user_id,
        requester_role=principal.role,
        idempotency_key=idempotency_key or "",
    )
    await session.commit()
    return {"correction_id": case.id, "status": case.status, "created": created}


@router.post("/credits/corrections/{correction_id}/approve", dependencies=[Depends(require_role("admin"))])
async def approve_credit_correction(
    correction_id: str,
    principal=Depends(require_role("admin")),
    session: AsyncSession = Depends(system_db_session),
):
    case = await CreditCorrectionService(session).approve(
        correction_id=correction_id,
        approver_id=principal.user_id,
        approver_role=principal.role,
    )
    await session.commit()
    return {
        "correction_id": case.id,
        "status": case.status,
        "approved_by": case.approved_by,
        "applied_transaction_id": case.applied_transaction_id,
    }


@router.post("/credits/corrections/{correction_id}/reject", dependencies=[Depends(require_role("admin"))])
async def reject_credit_correction(
    correction_id: str,
    body: CreditCorrectionRejection,
    principal=Depends(require_role("admin")),
    session: AsyncSession = Depends(system_db_session),
):
    case = await CreditCorrectionService(session).reject(
        correction_id=correction_id,
        approver_id=principal.user_id,
        approver_role=principal.role,
        reason=body.reason,
    )
    await session.commit()
    return {"correction_id": case.id, "status": case.status, "approved_by": case.approved_by}


@router.get("/generations/flagged", dependencies=[Depends(require_role("admin", "moderator", "support"))])
async def list_flagged_generations(limit: int = 50, session: AsyncSession = Depends(system_db_session)):
    """Generations the moderation service flagged for human review (not
    hard-blocked — those never got submitted at all) — see
    services/moderation/service.py's FLAG_FOR_REVIEW verdict."""
    from app.models.generation import Generation

    stmt = (
        select(Generation)
        .where(Generation.moderation_verdict == ModerationVerdict.FLAG_FOR_REVIEW)
        .order_by(Generation.created_at.desc())
        .limit(min(limit, 200))
    )
    rows = (await session.execute(stmt)).scalars().all()
    return {
        "generations": [
            {"id": r.id, "user_id": r.user_id, "type": r.type, "prompt": r.prompt, "status": r.status, "created_at": r.created_at}
            for r in rows
        ]
    }


@router.get("/users/{user_id}/generations", dependencies=[Depends(require_role("admin", "support"))])
async def list_user_generations_for_support(user_id: str, limit: int = 50, session: AsyncSession = Depends(system_db_session)):
    repo = GenerationRepository(session)
    rows = await repo.list_for_user(user_id, limit=limit)
    return {"generations": [{"id": r.id, "type": r.type, "status": r.status, "created_at": r.created_at} for r in rows]}


class SetEntitlementRequest(BaseModel):
    plan_key: str = Field(min_length=1, max_length=32)
    overrides: dict | None = None


@router.patch("/entitlements/{user_id}", dependencies=[Depends(require_role("admin", "billing"))])
async def set_user_entitlement(user_id: str, body: SetEntitlementRequest, session: AsyncSession = Depends(system_db_session)):
    if body.plan_key not in PLAN_CATALOG:
        from app.core.exceptions import InvalidGenerationParamsError
        raise InvalidGenerationParamsError("Unknown plan tier", details={"valid_plan_keys": sorted(PLAN_CATALOG)})
    record = await session.get(UserEntitlement, user_id)
    if not record:
        record = UserEntitlement(user_id=user_id, plan_key=body.plan_key, overrides=body.overrides)
        session.add(record)
    else:
        record.plan_key = body.plan_key
        record.overrides = body.overrides
    await session.commit()
    return {"user_id": user_id, "plan_key": record.plan_key, "overrides": record.overrides}


@router.get("/operations/summary", dependencies=[Depends(require_role("admin", "support", "operator"))])
async def operations_summary(session: AsyncSession = Depends(system_db_session)):
    """Small authenticated operational snapshot; detailed timeseries stay in Prometheus /metrics."""
    from app.models.generation import Generation
    from app.models.provider_health import ProviderHealth
    since = datetime.now(UTC) - timedelta(hours=24)
    counts = (await session.execute(
        select(Generation.status, func.count(Generation.id))
        .where(Generation.created_at >= since).group_by(Generation.status)
    )).all()
    providers = (await session.execute(select(ProviderHealth).order_by(ProviderHealth.updated_at.desc()))).scalars().all()
    return {
        "window_hours": 24,
        "generation_counts": {str(status): int(count) for status, count in counts},
        "provider_health": [{"provider": row.provider, "capability": row.capability, "model_id": row.model_id,
                             "status": row.status, "success_count": row.success_count,
                             "failure_count": row.failure_count, "timeout_count": row.timeout_count,
                             "avg_latency_ms": float(row.avg_latency_ms) if row.avg_latency_ms is not None else None,
                             "last_success_at": row.last_success_at.isoformat() if row.last_success_at else None,
                             "last_failure_at": row.last_failure_at.isoformat() if row.last_failure_at else None}
                            for row in providers],
        "metrics_path": "/metrics",
    }
