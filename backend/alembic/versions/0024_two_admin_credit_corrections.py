"""Persist two-admin approval for settled credit corrections.

Revision ID: 0024_two_admin_credit_corrections
Revises: 0023_production_partial_settlement
"""

import sqlalchemy as sa

from alembic import op

revision = "0024_two_admin_credit_corrections"
down_revision = "0023_production_partial_settlement"
branch_labels = None
depends_on = None

SCHEMA = "core"


def upgrade() -> None:
    op.create_table(
        "credit_correction_case",
        sa.Column("id", sa.String(128), primary_key=True),
        sa.Column("source_transaction_id", sa.String(128), sa.ForeignKey(f"{SCHEMA}.credit_transaction.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("user_id", sa.String(191), nullable=False),
        sa.Column("settled_amount", sa.Integer(), nullable=False),
        sa.Column("amount", sa.Integer(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("requested_by", sa.String(191), nullable=False),
        sa.Column("idempotency_key", sa.String(191), nullable=False),
        sa.Column("request_fingerprint", sa.String(64), nullable=False),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("approved_by", sa.String(191)),
        sa.Column("approved_at", sa.DateTime(timezone=True)),
        sa.Column("decision_reason", sa.Text()),
        sa.Column("applied_transaction_id", sa.String(128), sa.ForeignKey(f"{SCHEMA}.credit_transaction.id", ondelete="RESTRICT"), unique=True),
        sa.UniqueConstraint("requested_by", "idempotency_key", name="uq_credit_correction_request_key"),
        sa.CheckConstraint("amount <> 0", name="ck_credit_correction_nonzero_amount"),
        sa.CheckConstraint("status IN ('pending', 'applied', 'rejected')", name="ck_credit_correction_status"),
        schema=SCHEMA,
    )
    op.create_index("ix_credit_correction_case_user_id", "credit_correction_case", ["user_id"], schema=SCHEMA)
    op.create_index("ix_credit_correction_status_requested", "credit_correction_case", ["status", "requested_at"], schema=SCHEMA)
    op.create_index("ix_credit_correction_source_status", "credit_correction_case", ["source_transaction_id", "status"], schema=SCHEMA)
    op.execute(f'ALTER TABLE "{SCHEMA}"."credit_correction_case" ENABLE ROW LEVEL SECURITY')
    op.execute(f'ALTER TABLE "{SCHEMA}"."credit_correction_case" FORCE ROW LEVEL SECURITY')
    op.execute(
        f'CREATE POLICY credit_correction_case_admin_only ON "{SCHEMA}"."credit_correction_case" '
        "USING (current_setting('app.is_system_context', true) = 'true') "
        "WITH CHECK (current_setting('app.is_system_context', true) = 'true')"
    )

    op.create_table(
        "credit_correction_event",
        sa.Column("id", sa.String(128), primary_key=True),
        sa.Column("correction_id", sa.String(128), sa.ForeignKey(f"{SCHEMA}.credit_correction_case.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("actor_id", sa.String(191), nullable=False),
        sa.Column("actor_role", sa.String(32), nullable=False),
        sa.Column("action", sa.String(64), nullable=False),
        sa.Column("details_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'::json")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        schema=SCHEMA,
    )
    op.create_index("ix_credit_correction_event_case_created", "credit_correction_event", ["correction_id", "created_at"], schema=SCHEMA)
    op.execute(f'ALTER TABLE "{SCHEMA}"."credit_correction_event" ENABLE ROW LEVEL SECURITY')
    op.execute(f'ALTER TABLE "{SCHEMA}"."credit_correction_event" FORCE ROW LEVEL SECURITY')
    op.execute(
        f'CREATE POLICY credit_correction_event_admin_only ON "{SCHEMA}"."credit_correction_event" '
        "USING (current_setting('app.is_system_context', true) = 'true') "
        "WITH CHECK (current_setting('app.is_system_context', true) = 'true')"
    )


def downgrade() -> None:
    op.execute(f'DROP POLICY IF EXISTS credit_correction_event_admin_only ON "{SCHEMA}"."credit_correction_event"')
    op.execute(f'ALTER TABLE "{SCHEMA}"."credit_correction_event" NO FORCE ROW LEVEL SECURITY')
    op.execute(f'ALTER TABLE "{SCHEMA}"."credit_correction_event" DISABLE ROW LEVEL SECURITY')
    op.drop_index("ix_credit_correction_event_case_created", table_name="credit_correction_event", schema=SCHEMA)
    op.drop_table("credit_correction_event", schema=SCHEMA)
    op.execute(f'DROP POLICY IF EXISTS credit_correction_case_admin_only ON "{SCHEMA}"."credit_correction_case"')
    op.execute(f'ALTER TABLE "{SCHEMA}"."credit_correction_case" NO FORCE ROW LEVEL SECURITY')
    op.execute(f'ALTER TABLE "{SCHEMA}"."credit_correction_case" DISABLE ROW LEVEL SECURITY')
    op.drop_index("ix_credit_correction_source_status", table_name="credit_correction_case", schema=SCHEMA)
    op.drop_index("ix_credit_correction_status_requested", table_name="credit_correction_case", schema=SCHEMA)
    op.drop_index("ix_credit_correction_case_user_id", table_name="credit_correction_case", schema=SCHEMA)
    op.drop_table("credit_correction_case", schema=SCHEMA)
