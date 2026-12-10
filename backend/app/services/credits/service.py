"""Credit reservation/charge/refund. Every method assumes it's running
inside a caller-managed transaction (no commit here) — see
GenerationService, which is the only place that owns transaction
boundaries per the architecture plan's Phase 4. This service just does the
row-locked read-modify-write and appends a ledger entry; the caller decides
when to commit or roll back."""
from hashlib import sha256
from uuid import uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import CreditTransactionType
from app.core.exceptions import InsufficientCreditsError, InvalidGenerationParamsError
from app.core.logging import get_logger
from app.models.credit import CreditTransaction
from app.repository.credits import CreditRepository

logger = get_logger(__name__)


class CreditService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.repo = CreditRepository(session)

    async def balance(self, user_id: str) -> int:
        return await self.repo.get_balance(user_id)

    async def lock_balance(self, user_id: str) -> int:
        """Serialize generation admission with reservations for this user."""
        return await self.repo.get_balance_for_update(user_id)

    async def reserve(self, user_id: str, generation_id: str | None, amount: int, description: str) -> int:
        before = await self.repo.get_balance_for_update(user_id)
        if before < amount:
            raise InsufficientCreditsError(
                f"Need {amount} credits, have {before}",
                details={"required_credits": amount, "available_credits": before},
            )
        after = before - amount
        await self.repo.set_balance(user_id, after)
        self.repo.record_transaction(
            CreditTransaction(
                id=uuid4().hex, user_id=user_id, generation_id=generation_id,
                type=CreditTransactionType.GENERATION_RESERVATION, amount=-amount,
                balance_before=before, balance_after=after, description=description,
            )
        )
        return after

    @staticmethod
    def refund_reference(generation_id: str, reservation: CreditTransaction | None) -> str:
        """Stable idempotency key for a generation's single refund.

        Accounting model: `create()` takes exactly one reservation per
        generation, and at most one refund is ever legitimate — the partial
        reconciliation refund on completion, or the full refund on
        failure/cancellation, never both. The reservation transaction id is
        therefore the stable identity of the refund operation. The fallback
        keeps refunds for legacy generations without a reservation ledger row
        deduplicated too.
        """
        if reservation is not None:
            return f"refund:{reservation.id}"
        return f"refund:generation:{generation_id}"

    async def refund(self, user_id: str, generation_id: str, amount: int, description: str) -> int:
        """Credit a generation refund at most once, enforced by the database.

        The balance row lock is taken first, so every reservation/refund for
        this user serializes here; the pre-check then sees a committed earlier
        refund on an ordinary retry. The partial unique index on
        `credit_transaction.external_reference` (migration 0012) is the final
        guard: a concurrent attempt that still reaches the insert loses it with
        `ON CONFLICT DO NOTHING` and must not touch the balance.

        Caller owns the transaction: the ledger row and the balance update
        commit (or roll back) together with the generation state change.
        """
        if amount <= 0:
            return await self.repo.get_balance(user_id)
        before = await self.repo.get_balance_for_update(user_id)
        reservation = await self.repo.get_reservation_for_generation(generation_id, user_id)
        refund_reference = self.refund_reference(generation_id, reservation)
        if reservation is not None:
            reserved = abs(int(reservation.amount))
            if amount > reserved:
                raise ValueError(
                    f"Refund of {amount} credits exceeds the {reserved}-credit "
                    f"reservation for generation {generation_id}"
                )
        # Covers ordinary retries and refunds recorded before this key existed
        # (those rows have no external_reference but match by generation).
        if (
            await self.repo.get_by_external_reference(refund_reference) is not None
            or await self.repo.get_refund_for_generation(generation_id, user_id) is not None
        ):
            logger.info(
                "credit_refund_already_settled",
                generation_id=generation_id, refund_reference=refund_reference,
            )
            return before
        after = before + amount
        recorded = await self.repo.record_transaction_once(CreditTransaction(
            id=uuid4().hex, user_id=user_id, generation_id=generation_id,
            type=CreditTransactionType.GENERATION_REFUND, amount=amount,
            balance_before=before, balance_after=after, description=description,
            external_reference=refund_reference,
        ))
        if not recorded:
            logger.info(
                "credit_refund_duplicate_ignored",
                generation_id=generation_id, refund_reference=refund_reference,
            )
            return await self.repo.get_balance(user_id)
        await self.repo.set_balance(user_id, after)
        return after

    async def refund_settlement_charge_once(
        self, user_id: str, generation_id: str, settlement_case_id: str, amount: int,
    ) -> bool:
        """Reverse one already-settled production charge under a case identity.

        Normal generation refunds intentionally allow only one refund per
        generation. A partial-production resolution is a separate, approved
        financial event, so it has its own stable identity linked to both the
        original generation and the settlement case.
        """
        amount = int(amount)
        if amount <= 0:
            return False
        reservation = await self.repo.get_reservation_for_generation(generation_id, user_id, for_update=True)
        if reservation is None:
            raise ValueError("Settlement refund does not match an existing generation reservation")
        from sqlalchemy import select

        from app.models.generation import Generation
        from app.services.credits.correction_rules import remaining_charge_reversal_budget
        from app.services.credits.reversal_budget import settled_charge_reversals

        generation = (await self.session.execute(
            select(Generation).where(Generation.id == generation_id).with_for_update()
        )).scalar_one_or_none()
        if (
            not generation
            or generation.user_id != user_id
            or generation.credits_charged is None
            or amount > int(generation.credits_charged)
            or amount > abs(int(reservation.amount))
        ):
            raise ValueError("Settlement refund does not match a settled generation charge")
        digest = sha256(f"{settlement_case_id}:{generation_id}".encode()).hexdigest()
        external_reference = f"production-settlement-refund:{digest}"
        before = await self.repo.get_balance_for_update(user_id)
        if await self.repo.get_by_external_reference(external_reference):
            return False
        prior_production_refunds, corrections = await settled_charge_reversals(
            self.session, reservation_id=reservation.id, generation_id=generation_id,
        )
        remaining = remaining_charge_reversal_budget(
            int(generation.credits_charged),
            production_refunds=prior_production_refunds,
            corrections=corrections,
        )
        if amount > remaining:
            raise ValueError("Settlement refund exceeds the remaining settled-charge reversal budget")
        after = before + amount
        recorded = await self.repo.record_transaction_once(CreditTransaction(
            id=uuid4().hex,
            user_id=user_id,
            generation_id=generation_id,
            type=CreditTransactionType.GENERATION_REFUND,
            amount=amount,
            balance_before=before,
            balance_after=after,
            description=f"Partial production settlement refund for case {settlement_case_id}",
            external_reference=external_reference,
        ))
        if not recorded:
            return False
        await self.repo.set_balance(user_id, after)
        return True

    async def grant(self, user_id: str, amount: int, description: str, txn_type: str = CreditTransactionType.GRANT) -> int:
        """Used by the Polar billing webhook relay (subscription renewal,
        signup bonus, admin adjustment) — never called from the generation
        path, which only reserves/refunds."""
        before = await self.repo.get_balance_for_update(user_id)
        after = before + amount
        await self.repo.set_balance(user_id, after)
        self.repo.record_transaction(
            CreditTransaction(
                id=uuid4().hex, user_id=user_id, generation_id=None, type=txn_type, amount=amount,
                balance_before=before, balance_after=after, description=description,
            )
        )
        return after


    async def grant_purchase_once(self, user_id: str, amount: int, description: str, external_reference: str) -> tuple[int, bool]:
        """Grant a paid credit pack exactly once for a verified Polar order ID.

        Returns (balance, newly_granted). Caller commits the transaction.
        The unique external_reference constraint is the final concurrency guard;
        the pre-check handles ordinary webhook retries without a uniqueness error.
        """
        from sqlalchemy import select
        if amount <= 0 or not external_reference or len(external_reference) > 191:
            raise ValueError("Invalid purchase grant")
        existing = (await self.session.execute(
            select(CreditTransaction).where(CreditTransaction.external_reference == external_reference)
        )).scalar_one_or_none()
        if existing:
            return await self.repo.get_balance(user_id), False
        before = await self.repo.get_balance_for_update(user_id)
        # Re-check after taking the user balance lock to serialize retries for this user.
        existing = (await self.session.execute(
            select(CreditTransaction).where(CreditTransaction.external_reference == external_reference)
        )).scalar_one_or_none()
        if existing:
            return before, False
        after = before + amount
        await self.repo.set_balance(user_id, after)
        self.repo.record_transaction(CreditTransaction(
            id=uuid4().hex, user_id=user_id, generation_id=None,
            type=CreditTransactionType.PURCHASE, amount=amount,
            balance_before=before, balance_after=after, description=description[:500],
            external_reference=external_reference,
        ))
        return after, True

    async def admin_adjust(self, user_id: str, amount: int, description: str) -> int:
        """Legacy one-step adjustment is disabled; use the two-admin flow."""
        raise InvalidGenerationParamsError(
            "Immediate credit adjustments are disabled; create a correction request for two-admin review",
        )

    async def apply_credit_correction_once(
        self, *, correction_id: str, approver_id: str, approver_role: str,
    ) -> tuple[str, bool]:
        """Apply one approved correction in the caller's transaction.

        This is the only service-level path for manual balance corrections.
        It rechecks separation of duties, the settled source entry, and the
        cumulative correction cap while holding database row locks. The
        external reference and ledger insert are the final replay guard.
        """
        from sqlalchemy import func, select

        from app.models.credit_correction import CreditCorrectionCase
        from app.models.generation import Generation
        from app.services.credits.correction_rules import settled_credit_amount

        if approver_role != "admin":
            raise InvalidGenerationParamsError("Only an authorized admin can apply a credit correction")
        case = (await self.session.execute(
            select(CreditCorrectionCase)
            .where(CreditCorrectionCase.id == correction_id)
            .with_for_update()
        )).scalar_one_or_none()
        if not case or case.status != "pending":
            raise InvalidGenerationParamsError("Credit correction is no longer pending")
        if case.requested_by == approver_id:
            raise InvalidGenerationParamsError("A different admin must approve this correction")
        source = (await self.session.execute(
            select(CreditTransaction)
            .where(CreditTransaction.id == case.source_transaction_id)
            .with_for_update()
        )).scalar_one_or_none()
        if not source or source.user_id != case.user_id:
            raise InvalidGenerationParamsError("Correction source is not a settled charge or refund")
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
        if (
            settled_amount == 0
            or case.amount == 0
            or (settled_amount > 0) == (case.amount > 0)
            or abs(case.amount) > abs(settled_amount)
        ):
            raise InvalidGenerationParamsError("Correction amount is not a valid reversal of the settled entry")
        if source.type == CreditTransactionType.GENERATION_RESERVATION and case.amount > 0:
            from app.services.credits.reversal_budget import settled_charge_reversals

            production_refunds, corrections = await settled_charge_reversals(
                self.session, reservation_id=source.id, generation_id=source.generation_id,
            )
            if production_refunds + sum(max(0, value) for value in corrections) > -settled_amount:
                raise InvalidGenerationParamsError("Correction exceeds the shared settled-charge reversal budget")
        prior_amount = (await self.session.execute(
            select(func.coalesce(func.sum(CreditCorrectionCase.amount), 0)).where(
                CreditCorrectionCase.source_transaction_id == source.id,
                CreditCorrectionCase.status == "applied",
            )
        )).scalar_one()
        if abs(int(prior_amount) + int(case.amount)) > abs(int(settled_amount)):
            raise InvalidGenerationParamsError("Correction exceeds the remaining settled amount")

        external_reference = f"credit-correction:{case.id}"
        existing = await self.repo.get_by_external_reference(external_reference)
        if existing:
            if (
                existing.user_id != case.user_id
                or existing.type != CreditTransactionType.ADMIN_ADJUSTMENT
                or existing.amount != case.amount
                or existing.generation_id != source.generation_id
            ):
                raise InvalidGenerationParamsError("Existing correction ledger entry does not match the request")
            return existing.id, False
        before = await self.repo.get_balance_for_update(case.user_id)
        after = before + int(case.amount)
        if after < 0:
            raise InsufficientCreditsError(
                "This correction would make the user's credit balance negative",
                details={"available_credits": before, "requested_adjustment": case.amount},
            )
        transaction_id = "ctx_" + uuid4().hex
        inserted = await self.repo.record_transaction_once(CreditTransaction(
            id=transaction_id,
            user_id=case.user_id,
            generation_id=source.generation_id,
            type=CreditTransactionType.ADMIN_ADJUSTMENT,
            amount=int(case.amount),
            balance_before=before,
            balance_after=after,
            description=f"Approved correction for settled transaction {source.id}: {case.reason}"[:500],
            external_reference=external_reference,
        ))
        if not inserted:
            existing = await self.repo.get_by_external_reference(external_reference)
            if not existing:
                raise InvalidGenerationParamsError("Correction ledger entry could not be verified")
            if (
                existing.user_id != case.user_id
                or existing.type != CreditTransactionType.ADMIN_ADJUSTMENT
                or existing.amount != case.amount
                or existing.generation_id != source.generation_id
            ):
                raise InvalidGenerationParamsError("Existing correction ledger entry does not match the request")
            return existing.id, False
        await self.repo.set_balance(case.user_id, after)
        return transaction_id, True

    async def transactions(self, user_id: str, *, limit: int = 100) -> list[dict]:
        return await self.repo.list_transactions(user_id, limit=limit)
