"""Durable record of a background AI Director run.

Why a table and not ARQ's in-Redis job state: the storyboard screen polls for
progress, and Redis is treated as a queue, not a source of truth here — an
eviction, a flush, or a worker restart would otherwise make an in-flight
planning request unanswerable ("is it still working or did it die?"). This
row is the source of truth; the ARQ job is only the worker hand-off.

One row per *attempt chain* for one planning request. A double-click or a
page reload reuses the queued/running row instead of starting a second
Director call (see services/planning.py::start_planning_job), which is what
keeps a retried click from creating duplicate Productions/plans.
"""
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin


class PlanningJob(Base, TimestampMixin):
    __tablename__ = "planning_job"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    project_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("project.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[str] = mapped_column(String(191), index=True)

    # app.core.constants.PlanningJobStatus
    status: Mapped[str] = mapped_column(String(32), default="queued", index=True)

    # The exact CreatePlanRequest body, so the job can replay the request the
    # user submitted without trusting anything the worker recomputes.
    request_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    # How many times a worker has picked this job up. ARQ re-runs a job whose
    # worker died; attempts bounds that so a poisoned job cannot loop forever.
    attempts: Mapped[int] = mapped_column(Integer, default=0)

    # Set on success: the Production this plan belongs to.
    production_id: Mapped[str | None] = mapped_column(String(128))
    # Set on failure. `error_details` keeps the validator's per-scene reasons
    # so the UI can show exactly what the user needs to change.
    error_code: Mapped[str | None] = mapped_column(String(64))
    error_message: Mapped[str | None] = mapped_column(Text)
    error_details: Mapped[dict[str, Any] | None] = mapped_column(JSON)

    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
