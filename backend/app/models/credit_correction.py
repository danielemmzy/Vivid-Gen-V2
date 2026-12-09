"""Auditable, two-admin correction requests for settled credit entries."""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


def _utcnow() -> datetime:
    return datetime.now(UTC)


class CreditCorrectionCase(Base):
    __tablename__ = "credit_correction_case"
    __table_args__ = (
        UniqueConstraint("requested_by", "idempotency_key", name="uq_credit_correction_request_key"),
        CheckConstraint("amount <> 0", name="ck_credit_correction_nonzero_amount"),
        CheckConstraint("status IN ('pending', 'applied', 'rejected')", name="ck_credit_correction_status"),
        Index("ix_credit_correction_status_requested", "status", "requested_at"),
        Index("ix_credit_correction_source_status", "source_transaction_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    source_transaction_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("credit_transaction.id", ondelete="RESTRICT"), nullable=False,
    )
    user_id: Mapped[str] = mapped_column(String(191), nullable=False, index=True)
    settled_amount: Mapped[int] = mapped_column(Integer, nullable=False)
    amount: Mapped[int] = mapped_column(Integer, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    requested_by: Mapped[str] = mapped_column(String(191), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(191), nullable=False)
    request_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    approved_by: Mapped[str | None] = mapped_column(String(191))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision_reason: Mapped[str | None] = mapped_column(Text)
    applied_transaction_id: Mapped[str | None] = mapped_column(
        String(128), ForeignKey("credit_transaction.id", ondelete="RESTRICT"), unique=True,
    )


class CreditCorrectionEvent(Base):
    __tablename__ = "credit_correction_event"
    __table_args__ = (Index("ix_credit_correction_event_case_created", "correction_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    correction_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("credit_correction_case.id", ondelete="RESTRICT"), nullable=False,
    )
    actor_id: Mapped[str] = mapped_column(String(191), nullable=False)
    actor_role: Mapped[str] = mapped_column(String(32), nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    details_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
