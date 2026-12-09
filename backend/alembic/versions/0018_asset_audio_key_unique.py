"""One project audio row per uploaded key.

The editor's `POST /projects/{id}/assets` endpoint is idempotent by key, but two
concurrent requests could both miss the pre-insert lookup and create duplicate
rows for one file. This partial unique index makes the database the final
authority for that case (and the route now inserts with `ON CONFLICT DO
NOTHING`); it is partial so generated/render assets with the same `s3_key`
across types are unaffected.

Existing data was checked for duplicates before adding the index.

Revision ID: 0018_asset_audio_key_unique
Revises: 0017_render_snapshots
"""
import sqlalchemy as sa

from alembic import op

revision = "0018_asset_audio_key_unique"
down_revision = "0017_render_snapshots"
branch_labels = None
depends_on = None

SCHEMA = "core"


def upgrade() -> None:
    op.create_index(
        "uq_asset_project_audio_key",
        "asset",
        ["project_id", "user_id", "s3_key"],
        unique=True,
        schema=SCHEMA,
        postgresql_where=sa.text("type = 'audio'"),
    )


def downgrade() -> None:
    op.drop_index(
        "uq_asset_project_audio_key",
        table_name="asset",
        schema=SCHEMA,
        postgresql_where=sa.text("type = 'audio'"),
    )
