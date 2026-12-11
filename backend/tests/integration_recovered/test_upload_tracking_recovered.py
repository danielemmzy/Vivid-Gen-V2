"""Database proof for tracked, size-reconciled direct uploads.

All storage calls are replaced with deterministic fakes; this suite never
connects to S3.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import settings
from app.core.exceptions import InvalidGenerationParamsError
from app.jobs.cleanup import purge_expired_temporary_uploads
from app.models.temporary_upload import TemporaryUpload
from app.routers.uploads import CompleteUploadRequest, PresignRequest, complete_upload, presign
from app.services.storage.upload_records import (
    require_validated_direct_uploads,
    validated_upload_key,
)

from .conftest import new_id

pytestmark = pytest.mark.integration


def _factory(engine):
    return async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


async def _new_user(engine, as_system) -> str:
    user_id = new_id("user")
    async with _factory(engine)() as session:
        await as_system(session)
        await session.execute(
            text('INSERT INTO auth."user" (id, name, email, "emailVerified", "updatedAt", credits) VALUES (:id, :name, :email, true, now(), 100)'),
            {"id": user_id, "name": "Upload Test", "email": f"{user_id}@example.invalid"},
        )
        await session.commit()
    return user_id


@pytest.mark.asyncio
async def test_upload_is_recorded_before_presign_and_completes_only_after_size_and_content_check(
    db_engine, as_system, monkeypatch,
):
    user_id = await _new_user(db_engine, as_system)
    observed: list[str] = []

    def fake_presign(_content_type, _extension, _purpose, *, object_key):
        observed.append(object_key)
        return "https://upload.invalid", object_key

    monkeypatch.setattr("app.routers.uploads.presign_upload", fake_presign)
    async with _factory(db_engine)() as session:
        await as_system(session)
        created = await presign(
            PresignRequest(file_name="sample.png", content_type="image/png", file_size_bytes=123),
            user_id=user_id, session=session,
        )
        assert created["upload_id"]

    async with _factory(db_engine)() as session:
        await as_system(session)
        reserved = (await session.execute(
            select(TemporaryUpload).where(TemporaryUpload.id == created["upload_id"])
        )).scalar_one()
        assert reserved.status == "reserved"
        assert reserved.declared_size_bytes == 123
        assert reserved.object_key == observed[0]

    monkeypatch.setattr("app.routers.uploads.object_size", lambda _key: 123)
    test_bytes = b"test image bytes for immutable upload identity"

    def fake_download(_key: str, path: str) -> None:
        from pathlib import Path
        Path(path).write_bytes(test_bytes)

    monkeypatch.setattr("app.routers.uploads.download_to_path", fake_download)
    monkeypatch.setattr("app.routers.uploads.upload_from_path", lambda *_args: None)
    monkeypatch.setattr("app.routers.uploads.validate_uploaded_file", lambda _path, _type: True)
    async with _factory(db_engine)() as session:
        await as_system(session)
        validated = await complete_upload(
            CompleteUploadRequest(upload_id=created["upload_id"]), user_id=user_id, session=session,
        )
        assert validated["status"] == "validated"
        assert validated["size_bytes"] == 123

    async with _factory(db_engine)() as session:
        await as_system(session)
        stored = await session.get(TemporaryUpload, created["upload_id"])
        assert stored.status == "validated"
        assert stored.validated_at is not None


@pytest.mark.asyncio
async def test_size_mismatch_marks_upload_invalid_and_never_validates_it(
    db_engine, as_system, monkeypatch,
):
    user_id = await _new_user(db_engine, as_system)
    monkeypatch.setattr(
        "app.routers.uploads.presign_upload",
        lambda _content_type, _extension, _purpose, *, object_key: ("https://upload.invalid", object_key),
    )
    async with _factory(db_engine)() as session:
        await as_system(session)
        created = await presign(
            PresignRequest(file_name="sample.png", content_type="image/png", file_size_bytes=123),
            user_id=user_id, session=session,
        )

    monkeypatch.setattr("app.routers.uploads.object_size", lambda _key: 124)
    async with _factory(db_engine)() as session:
        await as_system(session)
        with pytest.raises(InvalidGenerationParamsError):
            await complete_upload(
                CompleteUploadRequest(upload_id=created["upload_id"]), user_id=user_id, session=session,
            )

    async with _factory(db_engine)() as session:
        await as_system(session)
        stored = await session.get(TemporaryUpload, created["upload_id"])
        assert stored.status == "invalid"
        assert stored.actual_size_bytes == 124


@pytest.mark.asyncio
async def test_generation_input_rejects_direct_upload_until_validation(db_engine, as_system, as_user):
    user_id = await _new_user(db_engine, as_system)
    source_key = f"uploads/{user_id}/direct/image-to-video/{new_id('object')}.png"
    upload_id = new_id("upload")
    digest = "a" * 64
    key = validated_upload_key(
        input_prefix=settings.s3_input_prefix, user_id=user_id, purpose="image-to-video",
        upload_id=upload_id, sha256=digest, extension=".png",
    )

    async with _factory(db_engine)() as session:
        await as_user(session, user_id)
        with pytest.raises(InvalidGenerationParamsError):
            await require_validated_direct_uploads(session, user_id=user_id, keys=[key])

    async with _factory(db_engine)() as session:
        await as_system(session)
        session.add(TemporaryUpload(
            id=upload_id,
            user_id=user_id,
            object_key=key,
            source_object_key=source_key,
            purpose="image-to-video",
            declared_size_bytes=100,
            actual_size_bytes=100,
            declared_content_type="image/png",
            verified_content_type="image/png",
            validated_sha256=digest,
            status="validated",
            expires_at=datetime.now(UTC) + timedelta(hours=24),
            validated_at=datetime.now(UTC),
        ))
        await session.commit()

    async with _factory(db_engine)() as session:
        await as_user(session, user_id)
        await require_validated_direct_uploads(session, user_id=user_id, keys=[key], attach=True)
        record = (await session.execute(
            select(TemporaryUpload).where(TemporaryUpload.object_key == key)
        )).scalar_one()
        assert record.status == "attached"
        assert record.attached_at is not None


@pytest.mark.asyncio
async def test_expired_unattached_validated_upload_cannot_be_reused(db_engine, as_system, as_user):
    user_id = await _new_user(db_engine, as_system)
    key = f"uploads/{user_id}/direct/media/{new_id('object')}.png"
    async with _factory(db_engine)() as session:
        await as_system(session)
        session.add(TemporaryUpload(
            id=new_id("upload"), user_id=user_id, object_key=key, purpose="media",
            declared_size_bytes=10, actual_size_bytes=10, declared_content_type="image/png",
            verified_content_type="image/png", status="validated",
            expires_at=datetime.now(UTC) - timedelta(seconds=1), validated_at=datetime.now(UTC) - timedelta(hours=25),
        ))
        await session.commit()
    async with _factory(db_engine)() as session:
        await as_user(session, user_id)
        with pytest.raises(InvalidGenerationParamsError):
            await require_validated_direct_uploads(session, user_id=user_id, keys=[key])


@pytest.mark.asyncio
async def test_expired_unreferenced_upload_is_deleted_but_referenced_upload_is_preserved(
    db_engine, as_system, monkeypatch,
):
    from contextlib import asynccontextmanager

    from app.models.generation import Generation
    from app.models.project import Project

    user_id = await _new_user(db_engine, as_system)
    project_id = new_id("proj")
    unreferenced_key = f"uploads/{user_id}/direct/media/{new_id('object')}.png"
    referenced_key = f"uploads/{user_id}/direct/media/{new_id('object')}.png"
    async with _factory(db_engine)() as session:
        await as_system(session)
        session.add(Project(
            id=project_id, user_id=user_id, title="Upload cleanup", status="draft",
            aspect_ratio="16:9", resolution="720p",
        ))
        session.add_all([
            TemporaryUpload(
                id=new_id("upload"), user_id=user_id, object_key=unreferenced_key,
                purpose="media", declared_size_bytes=10, declared_content_type="image/png",
                status="validated", expires_at=datetime.now(UTC) - timedelta(hours=1),
                actual_size_bytes=10, verified_content_type="image/png",
                validated_at=datetime.now(UTC) - timedelta(hours=25),
            ),
            TemporaryUpload(
                id=new_id("upload"), user_id=user_id, object_key=referenced_key,
                purpose="media", declared_size_bytes=10, declared_content_type="image/png",
                status="validated", expires_at=datetime.now(UTC) - timedelta(hours=1),
                actual_size_bytes=10, verified_content_type="image/png",
                validated_at=datetime.now(UTC) - timedelta(hours=25),
            ),
        ])
        await session.flush()
        session.add(Generation(
            id=new_id("gen"), user_id=user_id, type="image_to_image", status="queued",
            model_id="flux-2", input_s3_key=referenced_key, credits_reserved=0,
            credits_charged=0, estimated_provider_cost_usd=0, retry_count=0,
            attempted_model_ids=[],
        ))
        await session.commit()

    @asynccontextmanager
    async def test_system_session():
        async with _factory(db_engine)() as session:
            await as_system(session)
            yield session

    deleted_keys: list[str] = []
    known_keys = {unreferenced_key, referenced_key}
    existing_keys = set(known_keys)

    def fake_exists(key: str) -> bool:
        if key not in known_keys:
            raise RuntimeError("out-of-fixture storage access blocked")
        return key in existing_keys

    def fake_delete(key: str) -> None:
        if key not in known_keys:
            raise RuntimeError("out-of-fixture storage delete blocked")
        deleted_keys.append(key)
        existing_keys.discard(key)

    monkeypatch.setattr("app.jobs.cleanup.system_session", test_system_session)
    monkeypatch.setattr("app.jobs.cleanup.object_exists", fake_exists)
    monkeypatch.setattr("app.jobs.cleanup.delete_object", fake_delete)

    removed = await purge_expired_temporary_uploads()

    async with _factory(db_engine)() as session:
        await as_system(session)
        rows = (await session.execute(
            select(TemporaryUpload).where(TemporaryUpload.object_key.in_([unreferenced_key, referenced_key]))
        )).scalars().all()
    by_key = {row.object_key: row for row in rows}
    # The shared disposable test DB may contain older expired rows from other
    # test runs. Assert this fixture's object-level outcome directly.
    assert removed >= 1
    assert deleted_keys == [unreferenced_key]
    assert by_key[unreferenced_key].status == "deleted"
    assert by_key[referenced_key].status == "referenced"


@pytest.mark.asyncio
async def test_expired_validated_upload_cleanup_uses_verified_identity_and_preserves_references(
    db_engine, as_system, monkeypatch,
):
    from contextlib import asynccontextmanager

    from app.models.generation import Generation

    user_id = await _new_user(db_engine, as_system)
    expired_at = datetime.now(UTC) - timedelta(hours=1)
    staging_key = f"uploads/{user_id}/direct/media/{new_id('staging')}.png"
    verified_upload_id = new_id("upload")
    referenced_upload_id = new_id("upload")
    verified_key = validated_upload_key(
        input_prefix=settings.s3_input_prefix,
        user_id=user_id,
        purpose="media",
        upload_id=verified_upload_id,
        sha256="a" * 64,
        extension=".png",
    )
    referenced_key = validated_upload_key(
        input_prefix=settings.s3_input_prefix,
        user_id=user_id,
        purpose="media",
        upload_id=referenced_upload_id,
        sha256="b" * 64,
        extension=".png",
    )
    validated_source = f"uploads/{user_id}/direct/media/{new_id('source')}.png"
    referenced_source = f"uploads/{user_id}/direct/media/{new_id('source')}.png"
    upload_ids = [new_id("upload"), verified_upload_id, referenced_upload_id]
    async with _factory(db_engine)() as session:
        await as_system(session)
        session.add_all([
            TemporaryUpload(
                id=upload_ids[0], user_id=user_id, object_key=staging_key, purpose="media",
                declared_size_bytes=10, declared_content_type="image/png", status="reserved",
                expires_at=expired_at,
            ),
            TemporaryUpload(
                id=upload_ids[1], user_id=user_id, object_key=verified_key,
                source_object_key=validated_source, validated_sha256="a" * 64,
                purpose="media", declared_size_bytes=10, actual_size_bytes=10,
                declared_content_type="image/png", verified_content_type="image/png",
                status="validated", expires_at=expired_at, validated_at=expired_at,
            ),
            TemporaryUpload(
                id=upload_ids[2], user_id=user_id, object_key=referenced_key,
                source_object_key=referenced_source, validated_sha256="b" * 64,
                purpose="media", declared_size_bytes=10, actual_size_bytes=10,
                declared_content_type="image/png", verified_content_type="image/png",
                status="validated", expires_at=expired_at, validated_at=expired_at,
            ),
        ])
        session.add(Generation(
            id=new_id("gen"), user_id=user_id, type="image_to_image", status="queued",
            model_id="flux-2", input_s3_key=referenced_key, credits_reserved=0,
            credits_charged=0, estimated_provider_cost_usd=0, retry_count=0,
            attempted_model_ids=[],
        ))
        await session.commit()

    @asynccontextmanager
    async def test_system_session():
        async with _factory(db_engine)() as session:
            await as_system(session)
            yield session

    existing = {staging_key, verified_key, referenced_key, validated_source, referenced_source}
    owned_keys = set(existing)
    deleted_keys: list[str] = []

    def object_exists(key: str) -> bool:
        if key not in owned_keys:
            raise RuntimeError("out-of-fixture storage access blocked")
        return key in existing

    def delete_object(key: str) -> None:
        if key not in owned_keys:
            raise RuntimeError("out-of-fixture storage delete blocked")
        deleted_keys.append(key)
        existing.discard(key)

    monkeypatch.setattr("app.jobs.cleanup.system_session", test_system_session)
    monkeypatch.setattr("app.jobs.cleanup.object_exists", object_exists)
    monkeypatch.setattr("app.jobs.cleanup.delete_object", delete_object)

    await purge_expired_temporary_uploads()

    async with _factory(db_engine)() as session:
        await as_system(session)
        rows = (await session.execute(
            select(TemporaryUpload).where(TemporaryUpload.id.in_(upload_ids))
        )).scalars().all()
    by_id = {row.id: row for row in rows}
    assert by_id[upload_ids[0]].status == "deleted"
    assert by_id[upload_ids[1]].status == "deleted"
    assert by_id[upload_ids[1]].source_object_key is None
    assert by_id[upload_ids[2]].status == "referenced"
    assert by_id[upload_ids[2]].source_object_key is None
    assert staging_key not in existing
    assert verified_key not in existing
    assert referenced_key in existing
    assert set(deleted_keys) == {staging_key, verified_key, validated_source, referenced_source}


@pytest.mark.asyncio
async def test_cleanup_wins_attachment_race_and_later_attachment_fails_closed(
    db_engine, as_system, as_user, monkeypatch,
):
    import asyncio
    import threading
    from contextlib import asynccontextmanager

    from app.models.project import Project

    user_id = await _new_user(db_engine, as_system)
    project_id = new_id("proj")
    upload_id = new_id("upload")
    key = validated_upload_key(
        input_prefix=settings.s3_input_prefix,
        user_id=user_id,
        purpose="media",
        upload_id=upload_id,
        sha256="c" * 64,
        extension=".png",
    )
    async with _factory(db_engine)() as session:
        await as_system(session)
        session.add(Project(
            id=project_id, user_id=user_id, title="Upload race", status="draft",
            aspect_ratio="16:9", resolution="720p",
        ))
        session.add(TemporaryUpload(
            id=upload_id, user_id=user_id, object_key=key, purpose="media",
            declared_size_bytes=10, actual_size_bytes=10, declared_content_type="image/png",
            verified_content_type="image/png", validated_sha256="c" * 64,
            status="validated", expires_at=datetime.now(UTC) - timedelta(hours=1),
            validated_at=datetime.now(UTC) - timedelta(hours=25),
        ))
        await session.commit()

    @asynccontextmanager
    async def test_system_session():
        async with _factory(db_engine)() as session:
            await as_system(session)
            yield session

    delete_started = threading.Event()
    allow_delete = threading.Event()
    object_present = True

    def object_exists(check_key: str) -> bool:
        if check_key != key:
            raise RuntimeError("out-of-fixture storage access blocked")
        return object_present

    def delete_object(delete_key: str) -> None:
        nonlocal object_present
        if delete_key != key:
            raise RuntimeError("out-of-fixture storage delete blocked")
        delete_started.set()
        if not allow_delete.wait(timeout=5):
            raise TimeoutError("test barrier timed out")
        object_present = False

    monkeypatch.setattr("app.jobs.cleanup.system_session", test_system_session)
    monkeypatch.setattr("app.jobs.cleanup.object_exists", object_exists)
    monkeypatch.setattr("app.jobs.cleanup.delete_object", delete_object)

    cleanup_task = asyncio.create_task(purge_expired_temporary_uploads())
    assert await asyncio.to_thread(delete_started.wait, 3)

    async def attach_upload():
        async with _factory(db_engine)() as session:
            await as_user(session, user_id)
            await require_validated_direct_uploads(
                session, user_id=user_id, keys=[key], attach=True, project_id=project_id,
            )
            await session.commit()

    attach_task = asyncio.create_task(attach_upload())
    await asyncio.sleep(0.1)
    assert not attach_task.done(), "attachment must wait for cleanup's upload-row lock"
    allow_delete.set()
    assert await asyncio.wait_for(cleanup_task, timeout=5) >= 1
    with pytest.raises(InvalidGenerationParamsError):
        await asyncio.wait_for(attach_task, timeout=5)

    async with _factory(db_engine)() as session:
        await as_system(session)
        upload = await session.get(TemporaryUpload, upload_id)
    assert not object_present
    assert upload.status == "deleted"
    assert upload.attached_at is None
    assert upload.attached_project_id is None


@pytest.mark.asyncio
async def test_uncertain_delete_and_crash_after_object_removal_recover_on_later_sweep(
    db_engine, as_system, monkeypatch,
):
    from contextlib import asynccontextmanager

    user_id = await _new_user(db_engine, as_system)
    upload_id = new_id("upload")
    key = validated_upload_key(
        input_prefix=settings.s3_input_prefix,
        user_id=user_id,
        purpose="media",
        upload_id=upload_id,
        sha256="d" * 64,
        extension=".png",
    )
    async with _factory(db_engine)() as session:
        await as_system(session)
        session.add(TemporaryUpload(
            id=upload_id, user_id=user_id, object_key=key, purpose="media",
            declared_size_bytes=10, actual_size_bytes=10, declared_content_type="image/png",
            verified_content_type="image/png", validated_sha256="d" * 64,
            status="validated", expires_at=datetime.now(UTC) - timedelta(hours=1),
            validated_at=datetime.now(UTC) - timedelta(hours=25),
        ))
        await session.commit()

    @asynccontextmanager
    async def test_system_session():
        async with _factory(db_engine)() as session:
            await as_system(session)
            yield session

    object_present = True
    existence_calls = 0

    def uncertain_object_exists(_key: str) -> bool:
        nonlocal existence_calls
        if _key != key:
            raise RuntimeError("out-of-fixture storage access blocked")
        existence_calls += 1
        if existence_calls == 2:
            raise TimeoutError("synthetic lost delete acknowledgement")
        return object_present

    def delete_object(_key: str) -> None:
        nonlocal object_present
        if _key != key:
            raise RuntimeError("out-of-fixture storage delete blocked")
        object_present = False

    monkeypatch.setattr("app.jobs.cleanup.system_session", test_system_session)
    monkeypatch.setattr("app.jobs.cleanup.object_exists", uncertain_object_exists)
    monkeypatch.setattr("app.jobs.cleanup.delete_object", delete_object)
    await purge_expired_temporary_uploads()

    async with _factory(db_engine)() as session:
        await as_system(session)
        upload = await session.get(TemporaryUpload, upload_id)
    assert not object_present
    assert upload.status == "validated", "uncertain S3 outcome must retain the row for reconciliation"

    # Simulate restart/retry after a crash between object removal and row commit.
    monkeypatch.setattr("app.jobs.cleanup.object_exists", lambda _key: False)
    await purge_expired_temporary_uploads()
    await purge_expired_temporary_uploads()

    async with _factory(db_engine)() as session:
        await as_system(session)
        upload = await session.get(TemporaryUpload, upload_id)
    assert upload.status == "deleted"


@pytest.mark.asyncio
async def test_database_commit_failure_after_delete_is_recovered_after_worker_restart(
    db_engine, as_system, monkeypatch,
):
    from contextlib import asynccontextmanager

    user_id = await _new_user(db_engine, as_system)
    upload_id = new_id("upload")
    key = validated_upload_key(
        input_prefix=settings.s3_input_prefix,
        user_id=user_id,
        purpose="media",
        upload_id=upload_id,
        sha256="e" * 64,
        extension=".png",
    )
    async with _factory(db_engine)() as session:
        await as_system(session)
        session.add(TemporaryUpload(
            id=upload_id, user_id=user_id, object_key=key, purpose="media",
            declared_size_bytes=10, actual_size_bytes=10, declared_content_type="image/png",
            verified_content_type="image/png", validated_sha256="e" * 64,
            status="validated", expires_at=datetime.now(UTC) - timedelta(hours=1),
            validated_at=datetime.now(UTC) - timedelta(hours=25),
        ))
        await session.commit()

    object_present = True
    deleted_keys: set[str] = set()

    def object_exists(check_key: str) -> bool:
        if check_key != key:
            raise RuntimeError("out-of-fixture storage access blocked")
        return object_present

    def delete_object(delete_key: str) -> None:
        nonlocal object_present
        if delete_key != key:
            raise RuntimeError("out-of-fixture storage delete blocked")
        object_present = False
        deleted_keys.add(delete_key)

    @asynccontextmanager
    async def interrupted_system_session():
        async with _factory(db_engine)() as session:
            await as_system(session)
            original_commit = session.commit
            async def fail_commit_once():
                session.commit = original_commit
                raise RuntimeError("synthetic worker crash before database commit")
            session.commit = fail_commit_once
            yield session

    @asynccontextmanager
    async def restarted_system_session():
        async with _factory(db_engine)() as session:
            await as_system(session)
            yield session

    monkeypatch.setattr("app.jobs.cleanup.system_session", interrupted_system_session)
    monkeypatch.setattr("app.jobs.cleanup.object_exists", object_exists)
    monkeypatch.setattr("app.jobs.cleanup.delete_object", delete_object)
    with pytest.raises(RuntimeError, match="worker crash"):
        await purge_expired_temporary_uploads()

    async with _factory(db_engine)() as session:
        await as_system(session)
        upload = await session.get(TemporaryUpload, upload_id)
    assert not object_present
    assert deleted_keys == {key}
    assert upload.status == "validated"

    monkeypatch.setattr("app.jobs.cleanup.system_session", restarted_system_session)
    await purge_expired_temporary_uploads()
    async with _factory(db_engine)() as session:
        await as_system(session)
        upload = await session.get(TemporaryUpload, upload_id)
    assert upload.status == "deleted"
