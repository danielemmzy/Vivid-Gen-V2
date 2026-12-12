from datetime import datetime

from sqlalchemy import DateTime, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin


class SchedulerCheckpoint(Base, TimestampMixin):
    """System-owned durable cursor for bounded scheduler recovery scans."""

    __tablename__ = "scheduler_checkpoint"

    checkpoint_key: Mapped[str] = mapped_column(String(128), primary_key=True)
    cursor_created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cursor_id: Mapped[str | None] = mapped_column(String(128))
