"""Prevent duplicate generation movements in production budget ledger.

Revision ID: 0021_unique_generation_budget_movements
Revises: 0020_admin_review_cases
"""
from alembic import op


revision = "0021_unique_generation_budget_movements"
down_revision = "0020_admin_review_cases"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "uq_production_budget_ledger_generation_movement",
        "production_budget_ledger",
        ["production_id", "type", "reference_type", "reference_id"],
        unique=True,
        schema="core",
        postgresql_where="reference_type = 'generation' AND reference_id IS NOT NULL",
    )


def downgrade() -> None:
    op.drop_index(
        "uq_production_budget_ledger_generation_movement",
        table_name="production_budget_ledger",
        schema="core",
    )
