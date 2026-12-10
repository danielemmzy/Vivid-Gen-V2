"""Two-person approval workflow for corrections to settled credit entries."""

import hashlib
import json
from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import CreditTransactionType
from app.core.exceptions import IdempotencyConflictError, InvalidGenerationParamsError
from app.models.credit import CreditTransaction
from app.models.credit_correction import CreditCorrectionCase, CreditCorrectionEvent
from app.models.generation import Generation
from app.services.credits.correction_rules import (
    remaining_charge_reversal_budget,
    settled_credit_amount,
)
from app.services.credits.reversal_budget import settled_charge_reversals
from app.services.credits.service import CreditService


def correction_fingerprint(*, user_id: str, source_transaction_id: str, amount: int, reason: str) -> str:
    payload = {
        "user_id": user_id,
        "source_transaction_id": source_transaction_id,
        "amount": int(amount),
        "reason": " ".join(reason.split()),
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def validate_correction_amount(settled_amount: int, correction_amount: int) -> None:
    """Require an opposite-sign correction bounded by the settled ledger row."""
    settled_amount = int(settled_amount)
    correction_amount = int(correction_amount)
    if settled_amount == 0 or correction_amount == 0:
        raise ValueError("A correction and its settled ledger entry must be non-zero")
    if (settled_amount > 0) == (correction_amount > 0):
        raise ValueError("A correction must reverse the direction of its settled ledger entry")
    if abs(correction_amount) > abs(settled_amount):
        raise ValueError("A correction cannot exceed its settled ledger entry")


class CreditCorrectionService:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def request(
        self, *, source_transaction_id: str, amount: int, reason: str,
        requester_id: str, requester_role: str, idempotency_key: str,
    ) -> tuple[CreditCorrectionCase, bool]:
        if requester_role != "admin":
            raise InvalidGenerationParamsError("Only an authorized admin can request a financial correction")
        normalized_reason = " ".join(reason.split())
        if len(normalized_reason) < 12:
            raise InvalidGenerationParamsError("A correction reason must explain the requested change")
        key = idempotency_key.strip()
        if not key or len(key) > 191:
            raise InvalidGenerationParamsError("A valid Idempotency-Key is required")

        source = (await self.session.execute(
            select(CreditTransaction)
            .where(CreditTransaction.id == source_transaction_id)
            .with_for_update()
        )).scalar_one_or_none()
        if not source:
            raise InvalidGenerationParamsError("Settled credit transaction was not found")
        generation = None
        if source.type == CreditTransactionType.GENERATION_RESERVATION and source.generation_id:
            generation = (await self.session.execute(
                select(Generation)
                .where(Generation.id == source.generation_id)
                .with_for_update()
            )).scalar_one_or_none()
        try:
            settled_amount = settled_credit_amount(
                source.type,
                source.amount,
                generation_status=generation.status if generation else None,
                generation_credits_charged=generation.credits_charged if generation else None,
            )
        except ValueError as exc:
            raise InvalidGenerationParamsError(str(exc)) from exc
        try:
            validate_correction_amount(settled_amount, amount)
        except ValueError as exc:
            raise InvalidGenerationParamsError(str(exc)) from exc

        fingerprint = correction_fingerprint(
            user_id=source.user_id,
            source_transaction_id=source.id,
            amount=amount,
            reason=normalized_reason,
        )
        existing = (await self.session.execute(
            select(CreditCorrectionCase).where(
                CreditCorrectionCase.requested_by == requester_id,
                CreditCorrectionCase.idempotency_key == key,
            )
        )).scalar_one_or_none()
        if existing:
            if existing.request_fingerprint != fingerprint:
                raise IdempotencyConflictError("Idempotency-Key was already used with different correction data")
            return existing, False

        if source.type == CreditTransactionType.GENERATION_RESERVATION and amount > 0:
            production_refunds, corrections = await settled_charge_reversals(
                self.session, reservation_id=source.id, generation_id=source.generation_id,
            )
            remaining = remaining_charge_reversal_budget(
                -settled_amount, production_refunds=production_refunds, corrections=corrections,
            )
            if amount > remaining:
                raise InvalidGenerationParamsError(
                    "Pending corrections and production refunds leave insufficient charge to reverse",
                )

        reserved_amount = (await self.session.execute(
            select(func.coalesce(func.sum(CreditCorrectionCase.amount), 0)).where(
                CreditCorrectionCase.source_transaction_id == source.id,
                CreditCorrectionCase.status.in_(("pending", "applied")),
            )
        )).scalar_one()
        if abs(int(reserved_amount) + int(amount)) > abs(int(settled_amount)):
            raise InvalidGenerationParamsError("Pending and completed corrections cannot exceed the settled amount")

        case = CreditCorrectionCase(
            id="ccorr_" + uuid4().hex,
            source_transaction_id=source.id,
            user_id=source.user_id,
            settled_amount=settled_amount,
            amount=int(amount),
            reason=normalized_reason,
            status="pending",
            requested_by=requester_id,
            idempotency_key=key,
            request_fingerprint=fingerprint,
        )
        inserted = await self.session.execute(
            pg_insert(CreditCorrectionCase)
            .values(
                id=case.id,
                source_transaction_id=case.source_transaction_id,
                user_id=case.user_id,
                settled_amount=case.settled_amount,
                amount=case.amount,
                reason=case.reason,
                status=case.status,
                requested_by=case.requested_by,
                idempotency_key=case.idempotency_key,
                request_fingerprint=case.request_fingerprint,
                requested_at=datetime.now(UTC),
            )
            .on_conflict_do_nothing(index_elements=["requested_by", "idempotency_key"])
        )
        if not inserted.rowcount:
            existing = (await self.session.execute(
                select(CreditCorrectionCase).where(
                    CreditCorrectionCase.requested_by == requester_id,
                    CreditCorrectionCase.idempotency_key == key,
                )
            )).scalar_one()
            if existing.request_fingerprint != fingerprint:
                raise IdempotencyConflictError("Idempotency-Key was already used with different correction data")
            return existing, False

        self.session.add(CreditCorrectionEvent(
            id="ccreve_" + uuid4().hex,
            correction_id=case.id,
            actor_id=requester_id,
            actor_role="admin",
            action="correction_requested",
            details_json={
                "source_transaction_id": source.id,
                "settled_amount": settled_amount,
                "amount": int(amount),
                "reason": case.reason,
            },
        ))
        return case, True

    async def approve(self, *, correction_id: str, approver_id: str, approver_role: str) -> CreditCorrectionCase:
        if approver_role != "admin":
            raise InvalidGenerationParamsError("Only an authorized admin can approve a financial correction")
        case = (await self.session.execute(
            select(CreditCorrectionCase)
            .where(CreditCorrectionCase.id == correction_id)
            .with_for_update()
        )).scalar_one_or_none()
        if not case:
            raise InvalidGenerationParamsError("Credit correction was not found")
        if case.status != "pending":
            raise InvalidGenerationParamsError("Credit correction is no longer pending")
        if case.requested_by == approver_id:
            raise InvalidGenerationParamsError("A different admin must approve this correction")
        source = (await self.session.execute(
            select(CreditTransaction)
            .where(CreditTransaction.id == case.source_transaction_id)
            .with_for_update()
        )).scalar_one_or_none()
        if not source or source.user_id != case.user_id:
            raise InvalidGenerationParamsError("The settled transaction no longer matches this correction")

        generation = None
        if source.type == CreditTransactionType.GENERATION_RESERVATION and source.generation_id:
            generation = (await self.session.execute(
                select(Generation)
                .where(Generation.id == source.generation_id)
                .with_for_update()
            )).scalar_one_or_none()
        try:
            settled_amount = settled_credit_amount(
                source.type,
                source.amount,
                generation_status=generation.status if generation else None,
                generation_credits_charged=generation.credits_charged if generation else None,
            )
        except ValueError as exc:
            raise InvalidGenerationParamsError(str(exc)) from exc
        if settled_amount != case.settled_amount:
            raise InvalidGenerationParamsError("The settled amount changed after the correction was requested")

        try:
            validate_correction_amount(settled_amount, case.amount)
        except ValueError as exc:
            raise InvalidGenerationParamsError(str(exc)) from exc
        transaction_id, _ = await CreditService(self.session).apply_credit_correction_once(
            correction_id=case.id,
            approver_id=approver_id,
            approver_role=approver_role,
        )

        now = datetime.now(UTC)
        case.status = "applied"
        case.approved_by = approver_id
        case.approved_at = now
        case.applied_transaction_id = transaction_id
        self.session.add(CreditCorrectionEvent(
            id="ccreve_" + uuid4().hex,
            correction_id=case.id,
            actor_id=approver_id,
            actor_role="admin",
            action="correction_applied",
            details_json={
                "source_transaction_id": source.id,
                "correction_transaction_id": transaction_id,
                "amount": case.amount,
            },
        ))
        return case

    async def reject(
        self, *, correction_id: str, approver_id: str, approver_role: str, reason: str,
    ) -> CreditCorrectionCase:
        if approver_role != "admin":
            raise InvalidGenerationParamsError("Only an authorized admin can reject a financial correction")
        normalized_reason = " ".join(reason.split())
        if len(normalized_reason) < 12:
            raise InvalidGenerationParamsError("A rejection reason must explain the decision")
        case = (await self.session.execute(
            select(CreditCorrectionCase)
            .where(CreditCorrectionCase.id == correction_id)
            .with_for_update()
        )).scalar_one_or_none()
        if not case:
            raise InvalidGenerationParamsError("Credit correction was not found")
        if case.status != "pending":
            raise InvalidGenerationParamsError("Credit correction is no longer pending")
        if case.requested_by == approver_id:
            raise InvalidGenerationParamsError("A different admin must review this correction")
        case.status = "rejected"
        case.approved_by = approver_id
        case.approved_at = datetime.now(UTC)
        case.decision_reason = normalized_reason
        self.session.add(CreditCorrectionEvent(
            id="ccreve_" + uuid4().hex,
            correction_id=case.id,
            actor_id=approver_id,
            actor_role="admin",
            action="correction_rejected",
            details_json={"reason": case.decision_reason},
        ))
        return case
