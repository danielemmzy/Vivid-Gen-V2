"""At most one active planning job per project, enforced by the database.

`services/planning.py::start_planning_job` already reuses a queued/running job
instead of starting a second Director call, but that check is read-then-insert:
two submits at the same time (a double click, two tabs, a retried POST) can both
read "nothing active" and both insert. The project would then pay for two
Director calls and could end up with two Productions for one intent.

The fix belongs in Postgres for the same reason the RLS policies in 0002 do:
application discipline is necessary but not sufficient, and a future endpoint
must not be able to break this by forgetting a check. A partial unique index
allows any number of finished jobs (history stays readable) but only one
queued/running row per project.

Revision ID: 0016_active_planning_job
Revises: 0015_planning_jobs
"""
from alembic import op
import sqlalchemy as sa

revision = "0016_active_planning_job"
down_revision = "0015_planning_jobs"
branch_labels = None
depends_on = None

SCHEMA = "core"


def upgrade() -> None:
    op.create_index(
        "uq_planning_job_active_project",
        "planning_job",
        ["project_id"],
        unique=True,
        schema=SCHEMA,
        postgresql_where=sa.text("status IN ('queued', 'running')"),
    )


def downgrade() -> None:
    op.drop_index(
        "uq_planning_job_active_project", table_name="planning_job", schema=SCHEMA
    )
