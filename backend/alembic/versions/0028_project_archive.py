"""Add core.project.archived_at for the approved project archive contract.

Revision ID: 0028_project_archive
Revises: 0027_scheduler_recovery_checkpoint

PD-77/PD-78 settle the archive rule (one active project at a time, no automatic
archive, explicit wording when unarchive is blocked). The product had no storage
for the archived state at all, so this adds a nullable timestamp instead of
overwriting `status`: archiving must never destroy the lifecycle status a user
sees when the project is restored.
"""
import sqlalchemy as sa
from alembic import op


revision = "0028_project_archive"
down_revision = "0027_scheduler_recovery_checkpoint"
branch_labels = None
depends_on = None

SCHEMA = "core"


def upgrade() -> None:
    op.add_column(
        "project",
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_project_user_id_archived_at",
        "project",
        ["user_id", "archived_at"],
        unique=False,
        schema=SCHEMA,
    )


def downgrade() -> None:
    op.drop_index("ix_project_user_id_archived_at", table_name="project", schema=SCHEMA)
    op.drop_column("project", "archived_at", schema=SCHEMA)
