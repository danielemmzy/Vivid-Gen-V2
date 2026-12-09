from datetime import UTC, datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Index, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


def _utcnow() -> datetime:
    return datetime.now(UTC)


class AdminReviewCase(Base):
    """Durable queue item for a generation whose provider outcome is uncertain."""

    __tablename__ = "admin_review_case"
    __table_args__ = (Index("ix_admin_review_case_status_detected", "status", "detected_at"),)

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    generation_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("generation.id", ondelete="RESTRICT"), unique=True, nullable=False,
    )
    user_id: Mapped[str] = mapped_column(String(191), nullable=False, index=True)
    provider: Mapped[str | None] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(String(32), default="open", nullable=False)
    reason: Mapped[str] = mapped_column(String(128), nullable=False)
    evidence_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    accepted_by: Mapped[str | None] = mapped_column(String(191))
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    initial_action: Mapped[str | None] = mapped_column(Text)
    decision: Mapped[str | None] = mapped_column(String(64))
    decision_reason: Mapped[str | None] = mapped_column(Text)
    resolved_by: Mapped[str | None] = mapped_column(String(191))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AdminReviewEvent(Base):
    """Append-only history of investigation evidence and financial decisions."""

    __tablename__ = "admin_review_event"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    case_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("admin_review_case.id", ondelete="RESTRICT"), nullable=False, index=True,
    )
    actor_id: Mapped[str] = mapped_column(String(191), nullable=False)
    actor_role: Mapped[str] = mapped_column(String(32), nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    details_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
