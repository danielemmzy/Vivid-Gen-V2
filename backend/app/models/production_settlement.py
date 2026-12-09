"""Durable review and user-choice record for partial production outcomes."""
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Index, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin


def _utcnow() -> datetime:
    return datetime.now(UTC)


class ProductionSettlementCase(Base, TimestampMixin):
    __tablename__ = "production_settlement_case"
    __table_args__ = (
        Index("ix_production_settlement_case_status_deadline", "status", "response_deadline"),
    )

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    production_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("production.id", ondelete="RESTRICT"), unique=True, nullable=False,
    )
    project_id: Mapped[str] = mapped_column(String(128), ForeignKey("project.id", ondelete="RESTRICT"), nullable=False)
    user_id: Mapped[str] = mapped_column(String(191), nullable=False, index=True)
    # open | in_review | waiting_for_evidence | awaiting_user_choice |
    # refund_processing | settled | escalated
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="awaiting_user_choice")
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    original_quote_credits: Mapped[int] = mapped_column(Integer, nullable=False)
    charged_credits: Mapped[int] = mapped_column(Integer, nullable=False)
    refund_credits: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    charge_snapshot_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    usable_outputs_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    failed_scenes_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    quote_snapshot_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    price_catalog_version: Mapped[str | None] = mapped_column(String(64))

    prompt_saved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    response_deadline: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    user_decision: Mapped[str | None] = mapped_column(String(64))
    user_decision_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    refund_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    refund_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    next_refund_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_refund_error: Mapped[str | None] = mapped_column(Text)
    settled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    accepted_by: Mapped[str | None] = mapped_column(String(191))
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    initial_action: Mapped[str | None] = mapped_column(Text)
    escalated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ProductionSettlementEvent(Base):
    __tablename__ = "production_settlement_event"
    __table_args__ = (Index("ix_production_settlement_event_case", "case_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    case_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("production_settlement_case.id", ondelete="RESTRICT"), nullable=False,
    )
    user_id: Mapped[str] = mapped_column(String(191), nullable=False)
    actor_id: Mapped[str] = mapped_column(String(191), nullable=False)
    actor_role: Mapped[str] = mapped_column(String(32), nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    details_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
