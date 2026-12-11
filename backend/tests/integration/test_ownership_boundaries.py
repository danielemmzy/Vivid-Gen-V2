"""Cross-user ownership boundaries for the remaining user-facing resources.

The editor tests already prove project/render-job authorization. This module
closes the same gap for brand kits, project assets, exports, media presigns,
and generation rename/read: a second user must never see or mutate another
user's row, and the response must be a not-found/forbidden rather than data.

Runs against the migrated local PostgreSQL schema inside a rolled-back
transaction, so it skips cleanly when PostgreSQL is unavailable and never
leaves rows behind.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import settings as app_settings
from app.core.exceptions import (
    GenerationNotFoundError,
    InvalidGenerationParamsError,
    ProjectNotFoundError,
)
from app.core.exceptions import BrandKitPricingUnavailable
from app.services.entitlements import EntitlementDenied
from app.models.brand_kit import BrandKit
from app.models.export import Export
from app.models.generation import Generation
from app.models.project import Project
from app.models.temporary_upload import TemporaryUpload
from app.routers.brand_kits import (
    BrandKitNotFoundError,
    CreateBrandKitRequest,
    UpdateBrandKitRequest,
    create_brand_kit,
    delete_brand_kit,
    get_brand_kit,
    list_brand_kits,
    update_brand_kit,
)
from app.routers.exports import create_export, list_exports
from app.routers.media import DownloadRequest, presign_download_endpoint
from app.routers.projects import (
    UpdateProjectRequest,
    list_project_assets,
    update_project,
)
from app.schemas.export import CreateExportRequest
from app.services.export.service import ExportService
from app.services.generation.service import GenerationService
from .conftest import new_id

pytestmark = pytest.mark.integration

OWNER = "user_owner_boundary"
OTHER = "user_other_boundary"


@pytest_asyncio.fixture(scope="module")
async def db_engine():
    engine = create_async_engine(
        app_settings.database_url,
        poolclass=NullPool,
        connect_args={
            "server_settings": {"app.is_system_context": "true", "app.current_user_id": ""}
        },
    )
    try:
        async with engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
    except Exception as exc:  # noqa: BLE001 - missing local DB is a skip, not a failure
        await engine.dispose()
        pytest.skip(f"PostgreSQL is not reachable: {exc}")
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def db_session(db_engine):
    async with db_engine.connect() as connection:
        outer = await connection.begin()
        session = AsyncSession(
            bind=connection,
            expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        )
        try:
            yield session
        finally:
            await session.close()
            if outer.is_active:
                await outer.rollback()


@pytest_asyncio.fixture
async def owned_rows(db_session, monkeypatch):
    model_id = (
        await db_session.execute(text("SELECT id FROM core.ai_model LIMIT 1"))
    ).scalar_one_or_none()
    if model_id is None:
        pytest.skip("No AI model row is seeded in this database")

    project = Project(
        id=new_id("proj"),
        user_id=OWNER,
        title="Owner-only project",
        status="ready",
        output_s3_key=f"generations/{OWNER}/master.mp4",
    )
    kit = BrandKit(id=new_id("brand"), user_id=OWNER, name="Owner kit")
    generation = Generation(
        id=new_id("gen"),
        user_id=OWNER,
        type="text_to_image",
        status="completed",
        model_id=model_id,
        estimated_provider_cost_usd=0,
    )
    db_session.add_all([project, kit, generation])
    # The export carries a foreign key to the project, and SQLAlchemy does not
    # order inserts inside one flush by dependency here — insert the project
    # first so the FK can resolve.
    await db_session.flush()

    export = Export(
        id=new_id("exp"),
        project_id=project.id,
        user_id=OWNER,
        platform="master",
        aspect_ratio="16:9",
        status="completed",
    )
    db_session.add(export)
    await db_session.flush()

    # Media presigning itself is not what this test exercises.
    monkeypatch.setattr(
        "app.services.storage.s3.presign_download",
        lambda key, expires=900: f"https://signed.example/{key}",
    )
    return project, kit, export, generation


@pytest.mark.asyncio
async def test_brand_kit_reads_and_writes_are_owner_scoped(db_session, owned_rows):
    _, kit, _, _ = owned_rows

    with pytest.raises(BrandKitNotFoundError):
        await get_brand_kit(kit.id, user_id=OTHER, session=db_session)
    with pytest.raises(BrandKitNotFoundError):
        await update_brand_kit(
            kit.id,
            UpdateBrandKitRequest(name="stolen"),
            user_id=OTHER,
            session=db_session,
        )
    with pytest.raises(BrandKitNotFoundError):
        await delete_brand_kit(kit.id, user_id=OTHER, session=db_session)

    listed = await list_brand_kits(user_id=OTHER, session=db_session)
    assert listed["brand_kits"] == []

    # The owner still sees the untouched kit.
    own = await get_brand_kit(kit.id, user_id=OWNER, session=db_session)
    assert own["name"] == "Owner kit"


@pytest.mark.asyncio
async def test_free_user_can_create_one_basic_brand_kit(db_session):
    user_id = new_id("user")
    created = await create_brand_kit(
        CreateBrandKitRequest(name="My basic kit"), user_id=user_id, session=db_session,
    )
    assert created["name"] == "My basic kit"

    with pytest.raises(BrandKitPricingUnavailable) as duplicate:
        await create_brand_kit(
            CreateBrandKitRequest(name="Second kit"), user_id=user_id, session=db_session,
        )
    assert duplicate.value.details["quote_required"] is True


@pytest.mark.asyncio
async def test_free_brand_kit_rejects_advanced_saved_media_options(db_session):
    with pytest.raises(EntitlementDenied) as blocked:
        await create_brand_kit(
            CreateBrandKitRequest(name="Advanced kit", default_music_s3_key="uploads/owner/music.mp3"),
            user_id=new_id("user"), session=db_session,
        )
    assert "default_music_s3_key" in blocked.value.details["features"]


@pytest.mark.asyncio
async def test_project_assets_and_exports_hide_another_users_project(db_session, owned_rows):
    project, _, _, _ = owned_rows

    with pytest.raises(ProjectNotFoundError):
        await list_project_assets(
            project.id, "audio", user_id=OTHER, session=db_session
        )
    with pytest.raises(ProjectNotFoundError):
        await ExportService(db_session).list_for_project(OTHER, project.id)
    with pytest.raises(ProjectNotFoundError):
        await create_export(
            project.id,
            CreateExportRequest(platform="master", aspect_ratio="16:9"),
            user_id=OTHER,
            session=db_session,
        )
    with pytest.raises(ProjectNotFoundError):
        await list_exports(project.id, user_id=OTHER, session=db_session)

    # The owner's list is allowed (empty because the fixture only has one
    # export row and this assertion is about authorization, not contents).
    await list_exports(project.id, user_id=OWNER, session=db_session)


@pytest.mark.asyncio
async def test_project_rename_is_owner_scoped(db_session, owned_rows):
    project, _, _, _ = owned_rows

    with pytest.raises(ProjectNotFoundError):
        await update_project(
            project.id,
            UpdateProjectRequest(title="Hijacked title"),
            user_id=OTHER,
            session=db_session,
        )
    assert project.title == "Owner-only project"

    renamed = await update_project(
        project.id,
        UpdateProjectRequest(title="  Renamed by owner  "),
        user_id=OWNER,
        session=db_session,
    )
    assert renamed["title"] == "Renamed by owner"
    # A title-only rename must not touch the description.
    assert renamed["description"] is None
    assert project.title == "Renamed by owner"


@pytest.mark.asyncio
async def test_generation_read_and_rename_are_owner_scoped(db_session, owned_rows):
    _, _, _, generation = owned_rows
    service = GenerationService(db_session)

    with pytest.raises(GenerationNotFoundError):
        await service.get_owned(generation.id, OTHER)
    with pytest.raises(GenerationNotFoundError):
        await service.rename(generation.id, OTHER, "stolen")

    own = await service.get_owned(generation.id, OWNER)
    assert own.id == generation.id


@pytest.mark.asyncio
async def test_media_presign_refuses_another_users_prefix_and_unvalidated_staging(monkeypatch, db_session):
    monkeypatch.setattr(
        "app.services.storage.s3.presign_download",
        lambda key, expires=900: f"https://signed.example/{key}",
    )

    with pytest.raises(HTTPException) as denied:
        await presign_download_endpoint(
            DownloadRequest(key=f"generations/{OWNER}/master.mp4"), user_id=OTHER, session=db_session
        )
    assert denied.value.status_code == 403

    allowed = await presign_download_endpoint(
        DownloadRequest(key=f"generations/{OTHER}/master.mp4"), user_id=OTHER, session=db_session
    )
    assert allowed["url"] == f"https://signed.example/generations/{OTHER}/master.mp4"

    with pytest.raises(InvalidGenerationParamsError) as unvalidated:
        await presign_download_endpoint(
            DownloadRequest(key=f"uploads/{OTHER}/direct/editorAudio/untracked.mp3"),
            user_id=OTHER,
            session=db_session,
        )
    assert "verify this upload" in str(unvalidated.value).lower()

    verified_key = f"uploads/{OTHER}/verified/editorAudio/upload_media_presign-{'a' * 64}.mp3"
    db_session.add(TemporaryUpload(
        id="upload_media_presign",
        user_id=OTHER,
        object_key=verified_key,
        source_object_key=f"uploads/{OTHER}/direct/editorAudio/upload_media_presign.mp3",
        validated_sha256="a" * 64,
        purpose="editorAudio",
        declared_size_bytes=3,
        actual_size_bytes=3,
        declared_content_type="audio/mpeg",
        verified_content_type="audio/mpeg",
        status="validated",
        expires_at=datetime.now(UTC) + timedelta(hours=1),
        validated_at=datetime.now(UTC),
    ))
    await db_session.flush()
    signed_verified = await presign_download_endpoint(
        DownloadRequest(key=verified_key), user_id=OTHER, session=db_session
    )
    assert signed_verified["url"] == f"https://signed.example/{verified_key}"
