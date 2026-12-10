import pytest

from app.core.constants import CreditTransactionType, GenerationStatus
from app.core.exceptions import InvalidGenerationParamsError
from app.services.credits.correction_rules import (
    remaining_charge_reversal_budget,
    settled_credit_amount,
)
from app.services.credits.corrections import (
    CreditCorrectionService,
    correction_fingerprint,
    validate_correction_amount,
)
from app.services.credits.service import CreditService


@pytest.mark.parametrize(
    ("settled_amount", "correction_amount"),
    [(-100, 25), (-100, 100), (100, -25), (100, -100)],
)
def test_correction_must_reverse_and_not_exceed_settled_entry(settled_amount, correction_amount):
    validate_correction_amount(settled_amount, correction_amount)


@pytest.mark.parametrize(
    ("settled_amount", "correction_amount"),
    [(-100, -1), (-100, 101), (100, 1), (100, -101), (0, 1), (100, 0)],
)
def test_invalid_correction_amount_is_rejected(settled_amount, correction_amount):
    with pytest.raises(ValueError):
        validate_correction_amount(settled_amount, correction_amount)


def test_remaining_charge_reversal_budget_is_shared_across_refund_mechanisms():
    # Either execution order sees the same canonical remaining amount.
    assert remaining_charge_reversal_budget(72, production_refunds=40, corrections=[20]) == 12
    assert remaining_charge_reversal_budget(72, production_refunds=60, corrections=[20]) == 0
    assert remaining_charge_reversal_budget(72, production_refunds=60, corrections=[20, 1]) == 0


def test_correction_fingerprint_is_stable_and_covers_material_fields():
    first = correction_fingerprint(
        user_id="user_1", source_transaction_id="txn_1", amount=25, reason="Duplicate charge",
    )
    retry = correction_fingerprint(
        user_id="user_1", source_transaction_id="txn_1", amount=25, reason="Duplicate charge",
    )
    changed = correction_fingerprint(
        user_id="user_1", source_transaction_id="txn_1", amount=26, reason="Duplicate charge",
    )

    assert first == retry
    assert first != changed


def test_completed_generation_reservation_maps_to_actual_settled_charge():
    assert settled_credit_amount(
        CreditTransactionType.GENERATION_RESERVATION,
        -100,
        generation_status=GenerationStatus.COMPLETED,
        generation_credits_charged=72,
    ) == -72


def test_charge_and_refund_use_their_own_settled_ledger_amounts():
    assert settled_credit_amount(CreditTransactionType.GENERATION_CHARGE, -80) == -80
    assert settled_credit_amount(CreditTransactionType.GENERATION_REFUND, 25) == 25


def test_unsettled_reservation_cannot_be_corrected():
    with pytest.raises(ValueError, match="completed generation"):
        settled_credit_amount(
            CreditTransactionType.GENERATION_RESERVATION,
            -100,
            generation_status=GenerationStatus.PROCESSING,
            generation_credits_charged=0,
        )


def test_generation_charge_cannot_exceed_reserved_debit():
    with pytest.raises(ValueError, match="exceeds its reservation"):
        settled_credit_amount(
            CreditTransactionType.GENERATION_RESERVATION,
            -50,
            generation_status=GenerationStatus.COMPLETED,
            generation_credits_charged=60,
        )


@pytest.mark.asyncio
async def test_legacy_one_step_adjustment_is_disabled():
    with pytest.raises(InvalidGenerationParamsError, match="two-admin"):
        await CreditService(None).admin_adjust("user_1", 50, "Correction")


@pytest.mark.asyncio
async def test_service_rejects_non_admin_before_database_access():
    with pytest.raises(InvalidGenerationParamsError, match="authorized admin"):
        await CreditService(None).apply_credit_correction_once(
            correction_id="correction_1", approver_id="support_1", approver_role="support",
        )


@pytest.mark.asyncio
async def test_correction_request_rejects_non_admin_before_database_access():
    with pytest.raises(InvalidGenerationParamsError, match="authorized admin"):
        await CreditCorrectionService(None).request(
            source_transaction_id="txn_1",
            amount=10,
            reason="Correct a duplicate charge",
            requester_id="billing_1",
            requester_role="billing",
            idempotency_key="key_1",
        )
