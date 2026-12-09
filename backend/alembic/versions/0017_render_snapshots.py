"""Render snapshots: per-render purpose, timeline revision, shot versions.

Additive only. Every new `render_job` column is nullable or defaulted, and the
two new `project` pointer columns are nullable, so an older backend keeps
working against the new schema and a failed/partial render can never overwrite
the last good master. The composite index serves the editor's two read paths:
"latest master for this project" and "is a preview already queued/running".

Revision ID: 0017_render_snapshots
Revises: 0016_active_planning_job
"""
import sqlalchemy as sa

from alembic import op

revision = "0017_render_snapshots"
down_revision = "0016_active_planning_job"
branch_labels = None
depends_on = None

SCHEMA = "core"


def upgrade() -> None:
    op.add_column(
        "render_job",
        sa.Column(
            "render_purpose",
            sa.String(length=16),
            nullable=False,
            server_default="master",
        ),
        schema=SCHEMA,
    )
    op.add_column(
        "render_job",
        sa.Column("timeline_revision", sa.Integer(), nullable=True),
        schema=SCHEMA,
    )
    op.add_column(
        "render_job",
        sa.Column("shot_versions_json", sa.JSON(), nullable=True),
        schema=SCHEMA,
    )
    op.add_column(
        "render_job",
        sa.Column("output_s3_key", sa.String(length=1024), nullable=True),
        schema=SCHEMA,
    )
    op.add_column(
        "render_job",
        sa.Column("duration_seconds", sa.Numeric(10, 3), nullable=True),
        schema=SCHEMA,
    )
    op.add_column(
        "render_job",
        sa.Column("catalog_version", sa.String(length=64), nullable=True),
        schema=SCHEMA,
    )

    op.add_column(
        "project",
        sa.Column("rendered_render_job_id", sa.String(length=128), nullable=True),
        schema=SCHEMA,
    )
    op.add_column(
        "project",
        sa.Column("rendered_revision", sa.Integer(), nullable=True),
        schema=SCHEMA,
    )

    op.create_index(
        "ix_render_job_project_purpose_created",
        "render_job",
        ["project_id", "render_purpose", sa.text("created_at DESC")],
        schema=SCHEMA,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_render_job_project_purpose_created",
        table_name="render_job",
        schema=SCHEMA,
    )
    op.drop_column("project", "rendered_revision", schema=SCHEMA)
    op.drop_column("project", "rendered_render_job_id", schema=SCHEMA)
    op.drop_column("render_job", "catalog_version", schema=SCHEMA)
    op.drop_column("render_job", "duration_seconds", schema=SCHEMA)
    op.drop_column("render_job", "output_s3_key", schema=SCHEMA)
    op.drop_column("render_job", "shot_versions_json", schema=SCHEMA)
    op.drop_column("render_job", "timeline_revision", schema=SCHEMA)
    op.drop_column("render_job", "render_purpose", schema=SCHEMA)
