"""Shared reversal accounting for a settled generation charge."""

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import CreditTransactionType
from app.models.credit import CreditTransaction
from app.models.credit_correction import CreditCorrectionCase


async def settled_charge_reversals(
    session: AsyncSession, *, reservation_id: str, generation_id: str,
) -> tuple[int, list[int]]:
    """Read all production refunds and reserved/applied corrections for a charge.

    Callers must hold the original reservation row ``FOR UPDATE`` before this
    read. That row is the shared transaction fence used by both settlement and
    correction paths.
    """
    prior_system_scope = await session.scalar(
        text("SELECT current_setting('app.is_system_context', true)")
    )
    try:
        # Correction rows are intentionally admin-only under RLS. The trusted
        # financial service needs the linked rows to enforce the shared cap
        # even when a customer initiates a production refund. Keep the elevated
        # scope limited to these source-id-scoped aggregate reads.
        await session.execute(
            text("SELECT set_config('app.is_system_context', 'true', true)")
        )
        production_refunds = int((await session.execute(
            select(func.coalesce(func.sum(CreditTransaction.amount), 0)).where(
                CreditTransaction.generation_id == generation_id,
                CreditTransaction.type == CreditTransactionType.GENERATION_REFUND,
                CreditTransaction.external_reference.like("production-settlement-refund:%"),
            )
        )).scalar_one())
        corrections = list((await session.execute(
            select(CreditCorrectionCase.amount).where(
                CreditCorrectionCase.source_transaction_id == reservation_id,
                CreditCorrectionCase.status.in_(("pending", "applied")),
                CreditCorrectionCase.amount > 0,
            )
        )).scalars().all())
        return production_refunds, [int(amount) for amount in corrections]
    finally:
        await session.execute(
            text("SELECT set_config('app.is_system_context', :scope, true)"),
            {"scope": prior_system_scope or "false"},
        )
