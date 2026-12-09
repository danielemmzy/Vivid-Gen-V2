"""Persist user-choice cases for partial production outcomes.

Revision ID: 0023_production_partial_settlement
Revises: 0022_temporary_upload_tracking
"""
import sqlalchemy as sa
from alembic import op


revision = "0023_production_partial_settlement"
down_revision = "0022_temporary_upload_tracking"
branch_labels = None
depends_on = None

SCHEMA = "core"
POLICY = "(current_setting('app.is_system_context', true) = 'true') OR (user_id = current_setting('app.current_user_id', true))"


def upgrade() -> None:
    op.create_table(
        "production_settlement_case",
        sa.Column("id", sa.String(128), primary_key=True),
        sa.Column("production_id", sa.String(128), sa.ForeignKey(f"{SCHEMA}.production.id", ondelete="RESTRICT"), nullable=False, unique=True),
        sa.Column("project_id", sa.String(128), sa.ForeignKey(f"{SCHEMA}.project.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("user_id", sa.String(191), nullable=False),
        sa.Column("status", sa.String(32), nullable=False, server_default="awaiting_user_choice"),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("original_quote_credits", sa.Integer(), nullable=False),
        sa.Column("charged_credits", sa.Integer(), nullable=False),
        sa.Column("refund_credits", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("charge_snapshot_json", sa.JSON(), nullable=False, server_default=sa.text("'[]'::json")),
        sa.Column("usable_outputs_json", sa.JSON(), nullable=False, server_default=sa.text("'[]'::json")),
        sa.Column("failed_scenes_json", sa.JSON(), nullable=False, server_default=sa.text("'[]'::json")),
        sa.Column("quote_snapshot_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'::json")),
        sa.Column("price_catalog_version", sa.String(64)),
        sa.Column("prompt_saved_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("response_deadline", sa.DateTime(timezone=True), nullable=False),
        sa.Column("user_decision", sa.String(64)),
        sa.Column("user_decision_at", sa.DateTime(timezone=True)),
        sa.Column("refund_started_at", sa.DateTime(timezone=True)),
        sa.Column("refund_attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("next_refund_retry_at", sa.DateTime(timezone=True)),
        sa.Column("last_refund_error", sa.Text()),
        sa.Column("settled_at", sa.DateTime(timezone=True)),
        sa.Column("accepted_by", sa.String(191)),
        sa.Column("accepted_at", sa.DateTime(timezone=True)),
        sa.Column("initial_action", sa.Text()),
        sa.Column("escalated_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        schema=SCHEMA,
    )
    op.create_index("ix_production_settlement_case_user_id", "production_settlement_case", ["user_id"], schema=SCHEMA)
    op.create_index("ix_production_settlement_case_status_deadline", "production_settlement_case", ["status", "response_deadline"], schema=SCHEMA)
    op.execute(f'ALTER TABLE "{SCHEMA}"."production_settlement_case" ENABLE ROW LEVEL SECURITY')
    op.execute(f'ALTER TABLE "{SCHEMA}"."production_settlement_case" FORCE ROW LEVEL SECURITY')
    op.execute(
        f'CREATE POLICY production_settlement_case_isolation ON "{SCHEMA}"."production_settlement_case" '
        f"USING ({POLICY}) WITH CHECK ({POLICY})"
    )

    op.create_table(
        "production_settlement_event",
        sa.Column("id", sa.String(128), primary_key=True),
        sa.Column("case_id", sa.String(128), sa.ForeignKey(f"{SCHEMA}.production_settlement_case.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("user_id", sa.String(191), nullable=False),
        sa.Column("actor_id", sa.String(191), nullable=False),
        sa.Column("actor_role", sa.String(32), nullable=False),
        sa.Column("action", sa.String(64), nullable=False),
        sa.Column("details_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'::json")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        schema=SCHEMA,
    )
    op.create_index("ix_production_settlement_event_case", "production_settlement_event", ["case_id", "created_at"], schema=SCHEMA)
    op.execute(f'ALTER TABLE "{SCHEMA}"."production_settlement_event" ENABLE ROW LEVEL SECURITY')
    op.execute(f'ALTER TABLE "{SCHEMA}"."production_settlement_event" FORCE ROW LEVEL SECURITY')
    op.execute(
        f'CREATE POLICY production_settlement_event_isolation ON "{SCHEMA}"."production_settlement_event" '
        f"USING ({POLICY}) WITH CHECK ({POLICY})"
    )


def downgrade() -> None:
    op.execute(f'DROP POLICY IF EXISTS production_settlement_event_isolation ON "{SCHEMA}"."production_settlement_event"')
    op.execute(f'ALTER TABLE "{SCHEMA}"."production_settlement_event" NO FORCE ROW LEVEL SECURITY')
    op.execute(f'ALTER TABLE "{SCHEMA}"."production_settlement_event" DISABLE ROW LEVEL SECURITY')
    op.drop_index("ix_production_settlement_event_case", table_name="production_settlement_event", schema=SCHEMA)
    op.drop_table("production_settlement_event", schema=SCHEMA)
    op.execute(f'DROP POLICY IF EXISTS production_settlement_case_isolation ON "{SCHEMA}"."production_settlement_case"')
    op.execute(f'ALTER TABLE "{SCHEMA}"."production_settlement_case" NO FORCE ROW LEVEL SECURITY')
    op.execute(f'ALTER TABLE "{SCHEMA}"."production_settlement_case" DISABLE ROW LEVEL SECURITY')
    op.drop_index("ix_production_settlement_case_status_deadline", table_name="production_settlement_case", schema=SCHEMA)
    op.drop_index("ix_production_settlement_case_user_id", table_name="production_settlement_case", schema=SCHEMA)
    op.drop_table("production_settlement_case", schema=SCHEMA)
