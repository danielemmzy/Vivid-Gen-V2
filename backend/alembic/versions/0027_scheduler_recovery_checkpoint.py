"""Persist bounded scheduler recovery scan progress in PostgreSQL.

Revision ID: 0027_scheduler_recovery_checkpoint
Revises: 0026_pin_validated_upload_bytes
"""
import sqlalchemy as sa
from alembic import op


revision = "0027_scheduler_recovery_checkpoint"
down_revision = "0026_pin_validated_upload_bytes"
branch_labels = None
depends_on = None

SCHEMA = "core"


def upgrade() -> None:
    op.create_table(
        "scheduler_checkpoint",
        sa.Column("checkpoint_key", sa.String(128), primary_key=True),
        sa.Column("cursor_created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cursor_id", sa.String(128), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "(cursor_created_at IS NULL AND cursor_id IS NULL) OR "
            "(cursor_created_at IS NOT NULL AND cursor_id IS NOT NULL)",
            name="ck_scheduler_checkpoint_cursor_pair",
        ),
        schema=SCHEMA,
    )
    op.execute(f'ALTER TABLE "{SCHEMA}"."scheduler_checkpoint" ENABLE ROW LEVEL SECURITY')
    op.execute(f'ALTER TABLE "{SCHEMA}"."scheduler_checkpoint" FORCE ROW LEVEL SECURITY')
    op.execute(
        f'CREATE POLICY scheduler_checkpoint_system_only ON "{SCHEMA}"."scheduler_checkpoint" '
        "USING (current_setting('app.is_system_context', true) = 'true') "
        "WITH CHECK (current_setting('app.is_system_context', true) = 'true')"
    )


def downgrade() -> None:
    op.drop_table("scheduler_checkpoint", schema=SCHEMA)
