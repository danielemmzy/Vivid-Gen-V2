"""Fast, DB-free tests for credit-refund idempotency (T11B).

What these tests prove
----------------------
`CreditService.refund` derives a stable idempotency key from the generation's
original reservation transaction, records the refund at most once, refuses a
refund larger than the reservation, and treats a lost insert race as "already
settled" instead of crediting twice.

What they do NOT prove
----------------------
`_FakeLedgerRepo` models the *contract* the service depends on (balance map,
key pre-check, insert-once) with no SQL, no locking and no unique index. It
cannot demonstrate PostgreSQL concurrency. That evidence lives in
`tests/integration_recovered/test_credit_refund_idempotency_recovered.py`,
which is skipped unless `TEST_DATABASE_URL` points at the disposable test
database.
"""
from __future__ import annotations

import pytest
from sqlalchemy.dialects import postgresql

from app.core.constants import CreditTransactionType
from app.models.credit import CreditTransaction
from app.repository.credits import insert_transaction_once_statement
from app.services.credits.service import CreditService

USER = "user-refund"
GEN = "gen-refund"


def _reservation(
    *, generation_id: str = GEN, user_id: str = USER, amount: int = 8,
    transaction_id: str = "reservation-1",
) -> CreditTransaction:
    return CreditTransaction(
        id=transaction_id, user_id=user_id, generation_id=generation_id,
        type=CreditTransactionType.GENERATION_RESERVATION, amount=-amount,
        balance_before=100, balance_after=100 - amount, description="Reserved",
    )


def _legacy_refund(**overrides) -> CreditTransaction:
    values = {
        "id": "legacy-refund", "user_id": USER, "generation_id": GEN,
        "type": CreditTransactionType.GENERATION_REFUND, "amount": 8,
        "balance_before": 92, "balance_after": 100, "description": "Refund: legacy",
    }
    values.update(overrides)
    return CreditTransaction(**values)


class _FakeLedgerRepo:
    """The ledger contract the refund path relies on, without SQL."""

    def __init__(self, balance=92, reservations=(), refunds=(), conflict=False):
        self.balance = balance
        self.reservations = {row.generation_id: row for row in reservations}
        self.transactions = list(refunds)
        self.conflict = conflict

    async def get_balance_for_update(self, user_id: str) -> int:
        return self.balance

    async def get_balance(self, user_id: str) -> int:
        return self.balance

    async def set_balance(self, user_id: str, new_balance: int) -> None:
        self.balance = new_balance

    async def get_reservation_for_generation(self, generation_id: str, user_id: str):
        return self.reservations.get(generation_id)

    async def get_by_external_reference(self, external_reference: str):
        return next(
            (row for row in self.transactions if row.external_reference == external_reference),
            None,
        )

    async def get_refund_for_generation(self, generation_id: str, user_id: str):
        return next(
            (
                row for row in self.transactions
                if row.generation_id == generation_id
                and row.type == CreditTransactionType.GENERATION_REFUND
            ),
            None,
        )

    async def record_transaction_once(self, txn: CreditTransaction) -> bool:
        if self.conflict or any(
            row.external_reference == txn.external_reference for row in self.transactions
        ):
            return False
        self.transactions.append(txn)
        return True

    def refunds(self) -> list[CreditTransaction]:
        return [
            row for row in self.transactions
            if row.type == CreditTransactionType.GENERATION_REFUND
        ]


def _service(repo: _FakeLedgerRepo) -> CreditService:
    service = CreditService(session=None)
    service.repo = repo
    return service


async def test_repeated_refund_returns_the_same_settled_outcome():
    """Criterion 1/4: a replay returns the settled balance and writes nothing."""
    repo = _FakeLedgerRepo(balance=92, reservations=[_reservation()])
    service = _service(repo)

    first = await service.refund(USER, GEN, 8, "Refund: PROVIDER_SUBMIT_FAILED")
    second = await service.refund(USER, GEN, 8, "Refund: PROVIDER_SUBMIT_FAILED")

    assert first == second == 100
    assert repo.balance == 100
    assert len(repo.refunds()) == 1


async def test_refund_reference_is_derived_from_the_reservation_transaction():
    repo = _FakeLedgerRepo(balance=92, reservations=[_reservation()])

    await _service(repo).refund(USER, GEN, 8, "Refund: PROVIDER_SUBMIT_FAILED")

    assert [row.external_reference for row in repo.refunds()] == ["refund:reservation-1"]


async def test_lost_unique_key_race_does_not_credit_the_balance():
    """Criterion 2/3 at the service boundary: a conflict means no balance change."""
    repo = _FakeLedgerRepo(balance=92, reservations=[_reservation()], conflict=True)

    result = await _service(repo).refund(USER, GEN, 8, "Refund: PROVIDER_SUBMIT_FAILED")

    assert result == 92
    assert repo.balance == 92
    assert repo.refunds() == []


async def test_refund_cannot_exceed_the_original_reservation():
    """Criterion 8: the ledger refuses a refund larger than what was taken."""
    repo = _FakeLedgerRepo(balance=92, reservations=[_reservation(amount=8)])

    with pytest.raises(ValueError, match="exceeds"):
        await _service(repo).refund(USER, GEN, 9, "Refund: too much")

    assert repo.balance == 92
    assert repo.refunds() == []


async def test_partial_reconciliation_refund_is_recorded_once():
    """The completion-time partial refund keeps its existing amount semantics."""
    repo = _FakeLedgerRepo(balance=92, reservations=[_reservation(amount=8)])
    service = _service(repo)

    assert await service.refund(USER, GEN, 3, "Billing reconciliation") == 95
    assert await service.refund(USER, GEN, 3, "Billing reconciliation") == 95

    assert repo.balance == 95
    assert [row.amount for row in repo.refunds()] == [3]


async def test_different_reservations_are_independently_refundable():
    """Criterion 7: the key is per reservation, not per user or per process."""
    repo = _FakeLedgerRepo(
        balance=87,
        reservations=[
            _reservation(generation_id="gen-a", transaction_id="reservation-a", amount=8),
            _reservation(generation_id="gen-b", transaction_id="reservation-b", amount=5),
        ],
    )
    service = _service(repo)

    assert await service.refund(USER, "gen-a", 8, "Refund: A") == 95
    assert await service.refund(USER, "gen-b", 5, "Refund: B") == 100

    assert repo.balance == 100
    assert {row.external_reference for row in repo.refunds()} == {
        "refund:reservation-a", "refund:reservation-b",
    }


async def test_legacy_refund_without_reference_blocks_a_second_refund():
    """Existing ledger rows (pre-idempotency-key) are recognized, not rewritten."""
    legacy = _legacy_refund()
    repo = _FakeLedgerRepo(balance=100, reservations=[_reservation()], refunds=[legacy])

    result = await _service(repo).refund(USER, GEN, 8, "Refund: retry")

    assert result == 100
    assert repo.balance == 100
    assert repo.refunds() == [legacy]


async def test_generation_without_reservation_uses_a_stable_fallback_key():
    repo = _FakeLedgerRepo(balance=96)
    service = _service(repo)

    assert await service.refund(USER, GEN, 4, "Refund: no reservation row") == 100
    assert await service.refund(USER, GEN, 4, "Refund: no reservation row") == 100

    assert repo.balance == 100
    assert [row.external_reference for row in repo.refunds()] == [f"refund:generation:{GEN}"]


async def test_zero_or_negative_refund_remains_a_no_op():
    """Existing behavior preserved: no ledger row, no key, no balance change."""
    repo = _FakeLedgerRepo(balance=92)
    service = _service(repo)

    assert await service.refund(USER, GEN, 0, "Refund: nothing") == 92
    assert await service.refund(USER, GEN, -5, "Refund: nothing") == 92
    assert repo.refunds() == []


def test_insert_statement_targets_the_partial_unique_index():
    """Static check (no DB): the ON CONFLICT inference matches migration 0012."""
    txn = CreditTransaction(
        id="refund-txn", user_id=USER, generation_id=GEN,
        type=CreditTransactionType.GENERATION_REFUND, amount=8,
        balance_before=92, balance_after=100, description="Refund: DB guard",
        external_reference="refund:reservation-1",
    )

    sql = " ".join(
        str(insert_transaction_once_statement(txn).compile(dialect=postgresql.dialect())).split()
    )

    assert "INSERT INTO core.credit_transaction" in sql
    assert (
        "ON CONFLICT (external_reference) WHERE external_reference IS NOT NULL DO NOTHING"
        in sql
    )
    # The key travels as a bound parameter, not as interpolated SQL.
    assert "%(external_reference)s" in sql
