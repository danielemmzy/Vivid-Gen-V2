"""Durable ownership and validation state for browser direct uploads."""
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin


class TemporaryUpload(Base, TimestampMixin):
    __tablename__ = "temporary_upload"
    __table_args__ = (Index("ix_temporary_upload_status_expires", "status", "expires_at"),)

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(191), nullable=False, index=True)
    object_key: Mapped[str] = mapped_column(String(1024), nullable=False, unique=True)
    source_object_key: Mapped[str | None] = mapped_column(String(1024), unique=True)
    validated_sha256: Mapped[str | None] = mapped_column(String(64))
    purpose: Mapped[str] = mapped_column(String(191), nullable=False)
    declared_size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    actual_size_bytes: Mapped[int | None] = mapped_column(Integer)
    declared_content_type: Mapped[str] = mapped_column(String(128), nullable=False)
    verified_content_type: Mapped[str | None] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="reserved")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    validated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attached_project_id: Mapped[str | None] = mapped_column(ForeignKey("project.id", ondelete="SET NULL"))
    attached_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
