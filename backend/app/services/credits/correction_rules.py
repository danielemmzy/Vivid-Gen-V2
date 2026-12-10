"""Pure rules for determining the amount represented by a settled ledger row."""

from app.core.constants import CreditTransactionType, GenerationStatus


def remaining_charge_reversal_budget(
    settled_charge: int, *, production_refunds: int, corrections: list[int],
) -> int:
    """Return the original charge amount not already reversed or reserved.

    Positive corrections include pending requests as well as applied ledger
    entries, preventing a production refund from racing an approved correction.
    Unused reservation releases are excluded by the caller.
    """
    charged = max(0, int(settled_charge))
    reversed_amount = max(0, int(production_refunds)) + sum(max(0, int(value)) for value in corrections)
    return max(0, charged - reversed_amount)


def settled_credit_amount(
    transaction_type: str,
    transaction_amount: int,
    *,
    generation_status: str | None = None,
    generation_credits_charged: int | None = None,
) -> int:
    """Return the signed amount a correction may reverse.

    V2 currently holds credits using a negative reservation row and refunds
    only the unused amount after successful work. The effective settled
    generation charge is therefore recorded on Generation.credits_charged,
    while the reservation row is retained as the immutable ledger reference.
    """
    if transaction_type == CreditTransactionType.GENERATION_CHARGE:
        return int(transaction_amount)
    if transaction_type == CreditTransactionType.GENERATION_REFUND:
        return int(transaction_amount)
    if transaction_type == CreditTransactionType.GENERATION_RESERVATION:
        if generation_status != GenerationStatus.COMPLETED or not generation_credits_charged:
            raise ValueError("Only a completed generation with a settled charge can be corrected")
        charged = int(generation_credits_charged)
        if charged <= 0:
            raise ValueError("The generation has no settled charge to correct")
        if charged > abs(int(transaction_amount)):
            raise ValueError("The settled generation charge exceeds its reservation")
        return -charged
    raise ValueError("Only settled generation charges or refunds can be corrected")
