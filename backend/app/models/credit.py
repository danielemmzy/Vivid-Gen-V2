from datetime import UTC, datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


def _utcnow() -> datetime:
    return datetime.now(UTC)


class CreditTransaction(Base):
    """Append-only ledger. Balances are never computed by summing this table
    at read time in the hot path (that's O(n) and racy) â€” the authoritative
    balance lives on auth.user.credits (Next.js schema) and is updated
    transactionally alongside each row here. This table exists for audit,
    dispute resolution, and reconciliation â€” treat it as immutable."""

    __tablename__ = "credit_transaction"
    # Mirrors migration 0012's DB-level idempotency guard for this column:
    # purchases (`grant_purchase_once`) and generation refunds both rely on it.
    __table_args__ = (
        Index(
            "uq_credit_transaction_external_reference",
            "external_reference",
            unique=True,
            postgresql_where=text("external_reference IS NOT NULL"),
        ),
    )

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(191), index=True)
    generation_id: Mapped[str | None] = mapped_column(String(128), ForeignKey("generation.id", ondelete="SET NULL"))

    # type: app.core.constants.CreditTransactionType
    type: Mapped[str] = mapped_column(String(128))
    amount: Mapped[int] = mapped_column(Integer)  # negative = debit, positive = credit
    balance_before: Mapped[int] = mapped_column(Integer)
    balance_after: Mapped[int] = mapped_column(Integer)
    description: Mapped[str] = mapped_column(String(500))
    external_reference: Mapped[str | None] = mapped_column(String(191))

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

