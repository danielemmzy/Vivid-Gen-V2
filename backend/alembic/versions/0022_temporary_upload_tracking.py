"""Track browser uploads before issuing presigned URLs.

Revision ID: 0022_temporary_upload_tracking
Revises: 0021_unique_generation_budget_movements
"""
import sqlalchemy as sa
from alembic import op


revision = "0022_temporary_upload_tracking"
down_revision = "0021_unique_generation_budget_movements"
branch_labels = None
depends_on = None

SCHEMA = "core"
POLICY = "(current_setting('app.is_system_context', true) = 'true') OR (user_id = current_setting('app.current_user_id', true))"


def upgrade() -> None:
    op.create_table(
        "temporary_upload",
        sa.Column("id", sa.String(128), primary_key=True),
        sa.Column("user_id", sa.String(191), nullable=False),
        sa.Column("object_key", sa.String(1024), nullable=False, unique=True),
        sa.Column("purpose", sa.String(191), nullable=False),
        sa.Column("declared_size_bytes", sa.Integer(), nullable=False),
        sa.Column("actual_size_bytes", sa.Integer()),
        sa.Column("declared_content_type", sa.String(128), nullable=False),
        sa.Column("verified_content_type", sa.String(128)),
        sa.Column("status", sa.String(32), nullable=False, server_default="reserved"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("validated_at", sa.DateTime(timezone=True)),
        sa.Column("attached_project_id", sa.String(128), sa.ForeignKey(f"{SCHEMA}.project.id", ondelete="SET NULL")),
        sa.Column("attached_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        schema=SCHEMA,
    )
    op.create_index("ix_temporary_upload_user_id", "temporary_upload", ["user_id"], schema=SCHEMA)
    op.create_index("ix_temporary_upload_status_expires", "temporary_upload", ["status", "expires_at"], schema=SCHEMA)
    op.execute(f'ALTER TABLE "{SCHEMA}"."temporary_upload" ENABLE ROW LEVEL SECURITY')
    op.execute(f'ALTER TABLE "{SCHEMA}"."temporary_upload" FORCE ROW LEVEL SECURITY')
    op.execute(
        f'CREATE POLICY temporary_upload_isolation ON "{SCHEMA}"."temporary_upload" '
        f"USING ({POLICY}) WITH CHECK ({POLICY})"
    )


def downgrade() -> None:
    op.execute(f'DROP POLICY IF EXISTS temporary_upload_isolation ON "{SCHEMA}"."temporary_upload"')
    op.execute(f'ALTER TABLE "{SCHEMA}"."temporary_upload" NO FORCE ROW LEVEL SECURITY')
    op.execute(f'ALTER TABLE "{SCHEMA}"."temporary_upload" DISABLE ROW LEVEL SECURITY')
    op.drop_index("ix_temporary_upload_status_expires", table_name="temporary_upload", schema=SCHEMA)
    op.drop_index("ix_temporary_upload_user_id", table_name="temporary_upload", schema=SCHEMA)
    op.drop_table("temporary_upload", schema=SCHEMA)
