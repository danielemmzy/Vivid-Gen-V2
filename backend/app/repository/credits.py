"""Credit ledger persistence. The authoritative balance lives on
auth.user.credits in the Next.js/Prisma schema — this service reaches
across schemas with a raw, parameterized UPDATE ... FOR UPDATE rather than
an ORM-mapped cross-schema model, since we deliberately don't want a
SQLAlchemy model here that looks like it owns that table (see Decision 2:
FastAPI owns core, Next.js owns auth). The row lock inside a single
transaction is what makes concurrent reservations for the same user safe."""
from datetime import UTC, datetime

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import CreditTransactionType
from app.models.credit import CreditTransaction


class InsufficientCreditsRow(Exception):
    def __init__(self, available: int, required: int):
        self.available = available
        self.required = required


def insert_transaction_once_statement(txn: CreditTransaction):
    """INSERT that yields to an existing idempotency key on conflict.

    Kept separate from `record_transaction_once` so the generated SQL can be
    asserted without a database. The `index_where` clause must name the same
    predicate as migration 0012's partial unique index, otherwise PostgreSQL
    cannot infer the index and the statement raises.
    """
    return (
        pg_insert(CreditTransaction)
        .values(
            id=txn.id,
            user_id=txn.user_id,
            generation_id=txn.generation_id,
            type=txn.type,
            amount=txn.amount,
            balance_before=txn.balance_before,
            balance_after=txn.balance_after,
            description=txn.description,
            external_reference=txn.external_reference,
            created_at=txn.created_at or datetime.now(UTC),
        )
        .on_conflict_do_nothing(
            index_elements=["external_reference"],
            index_where=text("external_reference IS NOT NULL"),
        )
    )


class CreditRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_balance_for_update(self, user_id: str) -> int:
        result = await self.session.execute(
            text('SELECT credits FROM auth."user" WHERE id = :uid FOR UPDATE'), {"uid": user_id}
        )
        row = result.first()
        if not row:
            raise ValueError(f"User {user_id} not found")
        return int(row[0])

    async def get_balance(self, user_id: str) -> int:
        result = await self.session.execute(text('SELECT credits FROM auth."user" WHERE id = :uid'), {"uid": user_id})
        row = result.first()
        return int(row[0]) if row else 0

    async def set_balance(self, user_id: str, new_balance: int) -> None:
        await self.session.execute(
            text('UPDATE auth."user" SET credits = :balance WHERE id = :uid'),
            {"balance": new_balance, "uid": user_id},
        )

    def record_transaction(self, txn: CreditTransaction) -> None:
        self.session.add(txn)

    async def get_reservation_for_generation(
        self, generation_id: str, user_id: str, *, for_update: bool = False,
    ) -> CreditTransaction | None:
        """The ledger row that took the reservation for this generation.

        `GenerationService.create` reserves exactly once, in the same
        transaction that inserts the generation, so at most one row matches.
        """
        stmt = (
            select(CreditTransaction)
            .where(
                CreditTransaction.generation_id == generation_id,
                CreditTransaction.user_id == user_id,
                CreditTransaction.type == CreditTransactionType.GENERATION_RESERVATION,
            )
            .order_by(CreditTransaction.created_at, CreditTransaction.id)
            .limit(1)
        )
        if for_update:
            stmt = stmt.with_for_update()
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def get_refund_for_generation(self, generation_id: str, user_id: str) -> CreditTransaction | None:
        """Any refund already recorded for this generation (legacy rows included)."""
        stmt = (
            select(CreditTransaction)
            .where(
                CreditTransaction.generation_id == generation_id,
                CreditTransaction.user_id == user_id,
                CreditTransaction.type == CreditTransactionType.GENERATION_REFUND,
            )
            .limit(1)
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def get_by_external_reference(self, external_reference: str) -> CreditTransaction | None:
        stmt = select(CreditTransaction).where(CreditTransaction.external_reference == external_reference)
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def record_transaction_once(self, txn: CreditTransaction) -> bool:
        """Append the ledger row unless its `external_reference` is taken.

        The partial unique index `uq_credit_transaction_external_reference`
        (migration 0012) is what makes this idempotent; `ON CONFLICT DO
        NOTHING` turns a lost race into `False` instead of an exception, so
        the caller can skip the balance adjustment. Returns True when this
        call inserted the row.
        """
        result = await self.session.execute(insert_transaction_once_statement(txn))
        return (result.rowcount or 0) == 1

    async def list_transactions(self, user_id: str, *, limit: int = 100) -> list[dict]:
        rows = (
            await self.session.execute(
                text(
                    "SELECT id, type, amount, balance_before, balance_after, description, created_at "
                    "FROM core.credit_transaction WHERE user_id = :uid ORDER BY created_at DESC LIMIT :limit"
                ),
                {"uid": user_id, "limit": limit},
            )
        ).mappings().all()
        return [dict(r) for r in rows]
