"""One project image row per uploaded key.

`POST /projects/{id}/assets?kind=image` registers editor overlay images on the
same path as music beds. Its idempotency pre-check has the same race as the
audio endpoint: two concurrent registrations can both miss the lookup and
insert. Migration 0018 solved that for `type = 'audio'`; this adds the matching
partial unique index for `type = 'image'` so `ON CONFLICT DO NOTHING` has a
constraint to target.

Partial (and separate from the audio index) so render-generated assets that
reuse a key across types are unaffected.

Revision ID: 0019_asset_image_key_unique
Revises: 0018_asset_audio_key_unique
"""
import sqlalchemy as sa

from alembic import op

revision = "0019_asset_image_key_unique"
down_revision = "0018_asset_audio_key_unique"
branch_labels = None
depends_on = None

SCHEMA = "core"


def upgrade() -> None:
    op.create_index(
        "uq_asset_project_image_key",
        "asset",
        ["project_id", "user_id", "s3_key"],
        unique=True,
        schema=SCHEMA,
        postgresql_where=sa.text("type = 'image'"),
    )


def downgrade() -> None:
    op.drop_index(
        "uq_asset_project_image_key",
        table_name="asset",
        schema=SCHEMA,
        postgresql_where=sa.text("type = 'image'"),
    )
