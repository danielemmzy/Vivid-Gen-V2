"""Shared inventory for persistent Vivid-managed objects in private storage."""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    CheckConstraint,
    DateTime,
    Index,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin


def _utcnow() -> datetime:
    return datetime.now(UTC)


class StoredFile(Base, TimestampMixin):
    __tablename__ = "stored_file"
    __table_args__ = (
        UniqueConstraint("storage_key", name="uq_stored_file_storage_key"),
        CheckConstraint("size_bytes IS NULL OR size_bytes >= 0", name="ck_stored_file_size_nonnegative"),
        CheckConstraint(
            "status IN ('available', 'reconciliation_required', 'trashed', 'deletion_pending', 'deleted')",
            name="ck_stored_file_status",
        ),
        Index("ix_stored_file_owner_status", "user_id", "status"),
        Index("ix_stored_file_project_category", "project_id", "category"),
        Index("ix_stored_file_retention", "status", "retention_until"),
    )

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(191), nullable=False, index=True)
    project_id: Mapped[str | None] = mapped_column(String(128), index=True)
    storage_key: Mapped[str] = mapped_column(String(1024), nullable=False)
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    source_record_type: Mapped[str] = mapped_column(String(64), nullable=False)
    source_record_id: Mapped[str | None] = mapped_column(String(128))
    content_type: Mapped[str | None] = mapped_column(String(128))
    size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    size_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="reconciliation_required")
    metadata_json: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    trashed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    retention_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_reconciled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reconciliation_error: Mapped[str | None] = mapped_column(Text)
