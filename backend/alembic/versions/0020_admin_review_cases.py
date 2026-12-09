"""Durable admin review queue and append-only decision evidence.

Revision ID: 0020_admin_review_cases
Revises: 0019_asset_image_key_unique
"""
import sqlalchemy as sa
from alembic import op


revision = "0020_admin_review_cases"
down_revision = "0019_asset_image_key_unique"
branch_labels = None
depends_on = None

SCHEMA = "core"
POLICY = "(current_setting('app.is_system_context', true) = 'true') OR (user_id = current_setting('app.current_user_id', true))"


def upgrade() -> None:
    op.create_table(
        "admin_review_case",
        sa.Column("id", sa.String(128), primary_key=True),
        sa.Column("generation_id", sa.String(128), sa.ForeignKey(f"{SCHEMA}.generation.id", ondelete="RESTRICT"), nullable=False, unique=True),
        sa.Column("user_id", sa.String(191), nullable=False),
        sa.Column("provider", sa.String(128)),
        sa.Column("status", sa.String(32), nullable=False, server_default="open"),
        sa.Column("reason", sa.String(128), nullable=False),
        sa.Column("evidence_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'::json")),
        sa.Column("detected_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("accepted_by", sa.String(191)),
        sa.Column("accepted_at", sa.DateTime(timezone=True)),
        sa.Column("initial_action", sa.Text()),
        sa.Column("decision", sa.String(64)),
        sa.Column("decision_reason", sa.Text()),
        sa.Column("resolved_by", sa.String(191)),
        sa.Column("resolved_at", sa.DateTime(timezone=True)),
        schema=SCHEMA,
    )
    op.create_index("ix_admin_review_case_user_id", "admin_review_case", ["user_id"], schema=SCHEMA)
    op.create_index("ix_admin_review_case_status_detected", "admin_review_case", ["status", "detected_at"], schema=SCHEMA)
    op.execute(f'ALTER TABLE "{SCHEMA}"."admin_review_case" ENABLE ROW LEVEL SECURITY')
    op.execute(f'ALTER TABLE "{SCHEMA}"."admin_review_case" FORCE ROW LEVEL SECURITY')
    op.execute(
        f'CREATE POLICY admin_review_case_isolation ON "{SCHEMA}"."admin_review_case" '
        f"USING ({POLICY}) WITH CHECK ({POLICY})"
    )

    op.create_table(
        "admin_review_event",
        sa.Column("id", sa.String(128), primary_key=True),
        sa.Column("case_id", sa.String(128), sa.ForeignKey(f"{SCHEMA}.admin_review_case.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("actor_id", sa.String(191), nullable=False),
        sa.Column("actor_role", sa.String(32), nullable=False),
        sa.Column("action", sa.String(64), nullable=False),
        sa.Column("details_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'::json")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        schema=SCHEMA,
    )
    op.create_index("ix_admin_review_event_case_id", "admin_review_event", ["case_id"], schema=SCHEMA)
    op.execute(f'ALTER TABLE "{SCHEMA}"."admin_review_event" ENABLE ROW LEVEL SECURITY')
    op.execute(f'ALTER TABLE "{SCHEMA}"."admin_review_event" FORCE ROW LEVEL SECURITY')
    op.execute(
        f'CREATE POLICY admin_review_event_system_only ON "{SCHEMA}"."admin_review_event" '
        "USING (current_setting('app.is_system_context', true) = 'true') "
        "WITH CHECK (current_setting('app.is_system_context', true) = 'true')"
    )


def downgrade() -> None:
    op.execute(f'DROP POLICY IF EXISTS admin_review_event_system_only ON "{SCHEMA}"."admin_review_event"')
    op.execute(f'ALTER TABLE "{SCHEMA}"."admin_review_event" NO FORCE ROW LEVEL SECURITY')
    op.execute(f'ALTER TABLE "{SCHEMA}"."admin_review_event" DISABLE ROW LEVEL SECURITY')
    op.drop_index("ix_admin_review_event_case_id", table_name="admin_review_event", schema=SCHEMA)
    op.drop_table("admin_review_event", schema=SCHEMA)
    op.execute(f'DROP POLICY IF EXISTS admin_review_case_isolation ON "{SCHEMA}"."admin_review_case"')
    op.execute(f'ALTER TABLE "{SCHEMA}"."admin_review_case" NO FORCE ROW LEVEL SECURITY')
    op.execute(f'ALTER TABLE "{SCHEMA}"."admin_review_case" DISABLE ROW LEVEL SECURITY')
    op.drop_index("ix_admin_review_case_status_detected", table_name="admin_review_case", schema=SCHEMA)
    op.drop_index("ix_admin_review_case_user_id", table_name="admin_review_case", schema=SCHEMA)
    op.drop_table("admin_review_case", schema=SCHEMA)
