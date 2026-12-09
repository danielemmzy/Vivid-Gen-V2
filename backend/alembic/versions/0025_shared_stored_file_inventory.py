"""Create a shared persistent-file inventory and backfill database-known keys.

Revision ID: 0025_shared_stored_file_inventory
Revises: 0024_two_admin_credit_corrections
"""

import sqlalchemy as sa
from alembic import op


revision = "0025_shared_stored_file_inventory"
down_revision = "0024_two_admin_credit_corrections"
branch_labels = None
depends_on = None

SCHEMA = "core"
POLICY = "(current_setting('app.is_system_context', true) = 'true') OR (user_id = current_setting('app.current_user_id', true))"


def upgrade() -> None:
    op.create_table(
        "stored_file",
        sa.Column("id", sa.String(128), primary_key=True),
        sa.Column("user_id", sa.String(191), nullable=False),
        sa.Column("project_id", sa.String(128)),
        sa.Column("storage_key", sa.String(1024), nullable=False),
        sa.Column("category", sa.String(32), nullable=False),
        sa.Column("source_record_type", sa.String(64), nullable=False),
        sa.Column("source_record_id", sa.String(128)),
        sa.Column("content_type", sa.String(128)),
        sa.Column("size_bytes", sa.BigInteger()),
        sa.Column("size_verified_at", sa.DateTime(timezone=True)),
        sa.Column("status", sa.String(32), nullable=False, server_default="reconciliation_required"),
        sa.Column("metadata_json", sa.JSON()),
        sa.Column("trashed_at", sa.DateTime(timezone=True)),
        sa.Column("retention_until", sa.DateTime(timezone=True)),
        sa.Column("deleted_at", sa.DateTime(timezone=True)),
        sa.Column("last_reconciled_at", sa.DateTime(timezone=True)),
        sa.Column("reconciliation_error", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("storage_key", name="uq_stored_file_storage_key"),
        sa.CheckConstraint("size_bytes IS NULL OR size_bytes >= 0", name="ck_stored_file_size_nonnegative"),
        sa.CheckConstraint(
            "status IN ('available', 'reconciliation_required', 'trashed', 'deletion_pending', 'deleted')",
            name="ck_stored_file_status",
        ),
        schema=SCHEMA,
    )
    op.create_index("ix_stored_file_user_id", "stored_file", ["user_id"], schema=SCHEMA)
    op.create_index("ix_stored_file_project_id", "stored_file", ["project_id"], schema=SCHEMA)
    op.create_index("ix_stored_file_owner_status", "stored_file", ["user_id", "status"], schema=SCHEMA)
    op.create_index("ix_stored_file_project_category", "stored_file", ["project_id", "category"], schema=SCHEMA)
    op.create_index("ix_stored_file_retention", "stored_file", ["status", "retention_until"], schema=SCHEMA)
    op.execute(f'ALTER TABLE "{SCHEMA}"."stored_file" ENABLE ROW LEVEL SECURITY')
    op.execute(f'ALTER TABLE "{SCHEMA}"."stored_file" FORCE ROW LEVEL SECURITY')
    op.execute(
        f'CREATE POLICY stored_file_isolation ON "{SCHEMA}"."stored_file" '
        f"USING ({POLICY}) WITH CHECK ({POLICY})"
    )

    # Database-known object keys are backfilled without touching S3. Their byte
    # sizes are unknown until the separate read-only reconciliation pass.
    op.execute(f'''WITH file_candidates AS (
        SELECT a.s3_key AS storage_key, a.user_id, a.project_id, a.type AS category,
               'asset' AS source_record_type, a.id AS source_record_id, a.mime_type AS content_type, 1 AS priority
        FROM "{SCHEMA}".asset a WHERE a.s3_key IS NOT NULL
        UNION ALL
        SELECT g.input_s3_key, g.user_id, g.project_id, 'upload', 'generation_input', g.id, NULL, 2
        FROM "{SCHEMA}".generation g WHERE g.input_s3_key IS NOT NULL
        UNION ALL
        SELECT g.secondary_input_s3_key, g.user_id, g.project_id, 'upload', 'generation_input', g.id, NULL, 2
        FROM "{SCHEMA}".generation g WHERE g.secondary_input_s3_key IS NOT NULL
        UNION ALL
        SELECT g.output_s3_key, g.user_id, g.project_id, 'generated', 'generation', g.id, NULL, 3
        FROM "{SCHEMA}".generation g WHERE g.output_s3_key IS NOT NULL
        UNION ALL
        SELECT g.thumbnail_s3_key, g.user_id, g.project_id, 'derivative', 'generation_thumbnail', g.id, 'image/jpeg', 4
        FROM "{SCHEMA}".generation g WHERE g.thumbnail_s3_key IS NOT NULL
        UNION ALL
        SELECT p.output_s3_key, p.user_id, p.id, 'render', 'project', p.id, NULL, 5
        FROM "{SCHEMA}".project p WHERE p.output_s3_key IS NOT NULL
        UNION ALL
        SELECT r.output_s3_key, r.user_id, r.project_id,
               CASE WHEN r.render_purpose = 'preview' THEN 'preview' ELSE 'render' END,
               'render_job', r.id, 'video/mp4', 6
        FROM "{SCHEMA}".render_job r WHERE r.output_s3_key IS NOT NULL
        UNION ALL
        SELECT v.s3_key, v.user_id, v.project_id, 'export', 'content_variant', v.id, 'video/mp4', 7
        FROM "{SCHEMA}".content_variant v WHERE v.s3_key IS NOT NULL
        UNION ALL
        SELECT e.s3_key, e.user_id, e.project_id, 'export', 'export', e.id, 'video/mp4', 8
        FROM "{SCHEMA}".export e WHERE e.s3_key IS NOT NULL
        UNION ALL
        SELECT b.logo_s3_key, b.user_id, NULL, 'branding', 'brand_kit', b.id, NULL, 9
        FROM "{SCHEMA}".brand_kit b WHERE b.logo_s3_key IS NOT NULL
        UNION ALL
        SELECT b.watermark_s3_key, b.user_id, NULL, 'branding', 'brand_kit', b.id, NULL, 9
        FROM "{SCHEMA}".brand_kit b WHERE b.watermark_s3_key IS NOT NULL
        UNION ALL
        SELECT b.default_music_s3_key, b.user_id, NULL, 'branding', 'brand_kit', b.id, NULL, 9
        FROM "{SCHEMA}".brand_kit b WHERE b.default_music_s3_key IS NOT NULL
        UNION ALL
        SELECT s.reference_frame_s3_key, p.user_id, s.project_id, 'upload', 'shot', s.id, 'image/jpeg', 10
        FROM "{SCHEMA}".shot s JOIN "{SCHEMA}".project p ON p.id = s.project_id
        WHERE s.reference_frame_s3_key IS NOT NULL
        UNION ALL
        SELECT s.reference_image_s3_key, p.user_id, s.project_id, 'upload', 'shot', s.id, NULL, 10
        FROM "{SCHEMA}".shot s JOIN "{SCHEMA}".project p ON p.id = s.project_id
        WHERE s.reference_image_s3_key IS NOT NULL
        UNION ALL
        SELECT json_array_elements_text(c.reference_s3_keys), p.user_id, c.project_id, 'upload', 'character', c.id, NULL, 11
        FROM "{SCHEMA}".character c JOIN "{SCHEMA}".project p ON p.id = c.project_id
        WHERE c.reference_s3_keys IS NOT NULL AND json_typeof(c.reference_s3_keys) = 'array'
    ), unambiguous_keys AS (
        SELECT storage_key
        FROM file_candidates
        WHERE storage_key IS NOT NULL AND user_id IS NOT NULL
        GROUP BY storage_key
        HAVING COUNT(DISTINCT user_id) = 1 AND COUNT(DISTINCT project_id) <= 1
    ), unique_files AS (
        SELECT DISTINCT ON (storage_key) storage_key, user_id, project_id, category,
               source_record_type, source_record_id, content_type
        FROM file_candidates
        WHERE storage_key IN (SELECT storage_key FROM unambiguous_keys)
        ORDER BY storage_key, priority, source_record_type, source_record_id
    )
    INSERT INTO "{SCHEMA}".stored_file
        (id, user_id, project_id, storage_key, category, source_record_type,
         source_record_id, content_type, size_bytes, status, metadata_json)
    SELECT 'stored_' || md5(storage_key), user_id, project_id, storage_key,
           category, source_record_type, source_record_id, content_type, NULL,
           'reconciliation_required', json_build_object('backfill_revision', '{revision}')
    FROM unique_files
    ON CONFLICT (storage_key) DO NOTHING''')


def downgrade() -> None:
    op.execute(f'DROP POLICY IF EXISTS stored_file_isolation ON "{SCHEMA}"."stored_file"')
    op.execute(f'ALTER TABLE "{SCHEMA}"."stored_file" NO FORCE ROW LEVEL SECURITY')
    op.execute(f'ALTER TABLE "{SCHEMA}"."stored_file" DISABLE ROW LEVEL SECURITY')
    op.drop_index("ix_stored_file_retention", table_name="stored_file", schema=SCHEMA)
    op.drop_index("ix_stored_file_project_category", table_name="stored_file", schema=SCHEMA)
    op.drop_index("ix_stored_file_owner_status", table_name="stored_file", schema=SCHEMA)
    op.drop_index("ix_stored_file_project_id", table_name="stored_file", schema=SCHEMA)
    op.drop_index("ix_stored_file_user_id", table_name="stored_file", schema=SCHEMA)
    op.drop_table("stored_file", schema=SCHEMA)
