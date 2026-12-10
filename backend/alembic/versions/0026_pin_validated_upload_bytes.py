"""Pin validated uploads to backend-owned immutable objects.

Revision ID: 0026_pin_validated_upload_bytes
Revises: 0025_shared_stored_file_inventory
"""
import sqlalchemy as sa
from alembic import op


revision = "0026_pin_validated_upload_bytes"
down_revision = "0025_shared_stored_file_inventory"
branch_labels = None
depends_on = None

SCHEMA = "core"


def upgrade() -> None:
    op.add_column("temporary_upload", sa.Column("source_object_key", sa.String(1024), nullable=True), schema=SCHEMA)
    op.add_column("temporary_upload", sa.Column("validated_sha256", sa.String(64), nullable=True), schema=SCHEMA)
    op.create_unique_constraint(
        "uq_temporary_upload_source_object_key", "temporary_upload", ["source_object_key"], schema=SCHEMA,
    )


def downgrade() -> None:
    op.drop_constraint("uq_temporary_upload_source_object_key", "temporary_upload", schema=SCHEMA, type_="unique")
    op.drop_column("temporary_upload", "validated_sha256", schema=SCHEMA)
    op.drop_column("temporary_upload", "source_object_key", schema=SCHEMA)
