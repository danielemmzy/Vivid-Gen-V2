"""Add planning_job: durable state for background AI Director runs.

Before this, `POST /projects/{id}/plan` held the HTTP request open for the
whole Director call (measured 9.8s-48.7s locally, bounded by the free-model
chain). The storyboard screen had no way to survive a slow provider, so
planning is being moved into the existing ARQ worker. This table is the
job's source of truth: the ARQ job is the hand-off, the row answers "is it
still working, did it fail, and why" after a page reload or worker restart.

Revision ID: 0015_planning_jobs
Revises: 0014_widen_varchar32_columns
"""
from alembic import op
import sqlalchemy as sa

revision = "0015_planning_jobs"
down_revision = "0014_widen_varchar32_columns"
branch_labels = None
depends_on = None

SCHEMA = "core"


def upgrade() -> None:
    op.create_table(
        "planning_job",
        sa.Column("id", sa.String(length=128), primary_key=True),
        sa.Column("project_id", sa.String(length=128), nullable=False),
        sa.Column("user_id", sa.String(length=191), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="queued"),
        sa.Column("request_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'::json")),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("production_id", sa.String(length=128), nullable=True),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("error_details", sa.JSON(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["project_id"], ["core.project.id"], ondelete="CASCADE"),
        schema=SCHEMA,
    )
    op.create_index("ix_planning_job_project_id", "planning_job", ["project_id"], schema=SCHEMA)
    op.create_index("ix_planning_job_user_id", "planning_job", ["user_id"], schema=SCHEMA)
    op.create_index("ix_planning_job_status", "planning_job", ["status"], schema=SCHEMA)
    # The UI asks for "the newest job for this project" on every page load.
    op.create_index(
        "ix_planning_job_project_created", "planning_job", ["project_id", "created_at"], schema=SCHEMA
    )

    # Same isolation rule as every other user-owned core table (see
    # 0002_row_level_security.py): the request session sees its own rows, the
    # worker's system_session sees everything.
    policy = (
        "(current_setting('app.is_system_context', true) = 'true') "
        "OR (user_id = current_setting('app.current_user_id', true))"
    )
    op.execute(f'ALTER TABLE "{SCHEMA}"."planning_job" ENABLE ROW LEVEL SECURITY')
    op.execute(f'ALTER TABLE "{SCHEMA}"."planning_job" FORCE ROW LEVEL SECURITY')
    op.execute(
        f'CREATE POLICY planning_job_isolation ON "{SCHEMA}"."planning_job" '
        f"USING ({policy}) WITH CHECK ({policy})"
    )


def downgrade() -> None:
    op.execute('DROP POLICY IF EXISTS planning_job_isolation ON "core"."planning_job"')
    op.execute('ALTER TABLE "core"."planning_job" NO FORCE ROW LEVEL SECURITY')
    op.execute('ALTER TABLE "core"."planning_job" DISABLE ROW LEVEL SECURITY')
    op.drop_index("ix_planning_job_project_created", table_name="planning_job", schema=SCHEMA)
    op.drop_index("ix_planning_job_status", table_name="planning_job", schema=SCHEMA)
    op.drop_index("ix_planning_job_user_id", table_name="planning_job", schema=SCHEMA)
    op.drop_index("ix_planning_job_project_id", table_name="planning_job", schema=SCHEMA)
    op.drop_table("planning_job", schema=SCHEMA)
