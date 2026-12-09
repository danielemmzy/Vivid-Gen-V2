"""V2 gap-closure: RenderJob. Previously a Project's render step was only
ever a 3-value status string on `Project` itself â€” no step list, no
attempt count, no persisted manifest, no per-attempt error. This table is
the single source of render observability the frontend polls against.

One row per render attempt for a Project (a retried render creates a new
row with `attempt` incremented, not an overwrite â€” so a failed attempt's
error is never lost when a second attempt is kicked off)."""
from datetime import datetime
from typing import Any

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin


class RenderJob(Base, TimestampMixin):
    __tablename__ = "render_job"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(128), ForeignKey("project.id", ondelete="CASCADE"), index=True)
    production_id: Mapped[str | None] = mapped_column(String(128), ForeignKey("production.id", ondelete="SET NULL"), index=True)
    user_id: Mapped[str] = mapped_column(String(191), index=True)

    # status: app.core.constants.RenderJobStatus
    status: Mapped[str] = mapped_column(String(128), default="queued")
    progress_percent: Mapped[int] = mapped_column(Integer, default=0)
    current_step: Mapped[str | None] = mapped_column(String(64))
    manifest_json: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    attempt: Mapped[int] = mapped_column(Integer, default=1)
    error: Mapped[str | None] = mapped_column(Text)
    output_asset_id: Mapped[str | None] = mapped_column(String(128), ForeignKey("asset.id", ondelete="SET NULL"))

    # --- 0017: render snapshots (editor master vs. preview) ---
    # `render_purpose` is "master" | "preview" (services/editor/render_state.py).
    # Existing rows default to master, which is what they were.
    render_purpose: Mapped[str] = mapped_column(
        String(16), default="master", server_default="master"
    )
    # The editor state actually rendered, captured when the job starts. A
    # preview or master render is judged stale by comparing these to the
    # project's current timeline revision and shot generation ids.
    timeline_revision: Mapped[int | None] = mapped_column(Integer)
    shot_versions_json: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    # Immutable per-render output; nothing overwrites an existing key.
    output_s3_key: Mapped[str | None] = mapped_column(String(1024))
    duration_seconds: Mapped[float | None] = mapped_column(Numeric(10, 3))
    catalog_version: Mapped[str | None] = mapped_column(String(64))

    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

