from datetime import UTC, datetime, timedelta
import hashlib
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.core.exceptions import InvalidGenerationParamsError
from app.routers import uploads
from app.services.storage.upload_records import validated_upload_key


def test_validated_upload_key_pins_owner_purpose_and_byte_digest():
    first = validated_upload_key(
        input_prefix="uploads", user_id="user-1", purpose="shortsSource",
        upload_id="upload-1", sha256="a" * 64, extension=".mp4",
    )
    changed = validated_upload_key(
        input_prefix="uploads", user_id="user-1", purpose="shortsSource",
        upload_id="upload-1", sha256="b" * 64, extension=".mp4",
    )
    other_owner = validated_upload_key(
        input_prefix="uploads", user_id="user-2", purpose="shortsSource",
        upload_id="upload-1", sha256="a" * 64, extension=".mp4",
    )

    assert first == f"uploads/user-1/verified/shortsSource/upload-1-{'a' * 64}.mp4"
    assert first != changed
    assert first != other_owner


class _Result:
    def __init__(self, row):
        self.row = row

    def scalar_one_or_none(self):
        return self.row


class _Session:
    def __init__(self, row):
        self.row = row
        self.commits = 0

    async def execute(self, _statement):
        return _Result(self.row)

    async def commit(self):
        self.commits += 1


def _upload_row():
    return SimpleNamespace(
        id="upload-immutable-test", user_id="user-1", object_key="uploads/user-1/direct/media/file.mp4",
        source_object_key=None, validated_sha256=None, purpose="media", declared_size_bytes=len(b"validated-byte"),
        actual_size_bytes=None, declared_content_type="video/mp4", verified_content_type=None,
        status="reserved", expires_at=datetime.now(UTC) + timedelta(hours=1), validated_at=None,
    )


@pytest.mark.asyncio
async def test_complete_upload_pins_validated_bytes_away_from_mutable_source(monkeypatch):
    row = _upload_row()
    session = _Session(row)
    storage = {row.object_key: b"validated-byte"}
    monkeypatch.setattr(uploads.settings, "s3_input_prefix", "uploads")
    monkeypatch.setattr(uploads.settings, "max_upload_bytes", 1024)
    monkeypatch.setattr(uploads, "object_size", lambda key: len(storage[key]) if key in storage else None)
    monkeypatch.setattr(uploads, "validate_uploaded_file", lambda *_args: True)

    def download(key, path):
        Path(path).write_bytes(storage[key])

    def upload(local_path, key, _content_type):
        storage[key] = Path(local_path).read_bytes()

    monkeypatch.setattr(uploads, "download_to_path", download)
    monkeypatch.setattr(uploads, "upload_from_path", upload)

    result = await uploads.complete_upload(
        uploads.CompleteUploadRequest(upload_id=row.id), user_id=row.user_id, session=session,
    )
    pinned = result["key"]
    storage[row.source_object_key] = b"replaced-by-late-presigned-put"

    assert result["status"] == "validated"
    assert row.object_key == pinned
    assert pinned.startswith("uploads/user-1/verified/media/")
    assert storage[pinned] == b"validated-byte"
    assert row.validated_sha256 == hashlib.sha256(b"validated-byte").hexdigest()


@pytest.mark.asyncio
async def test_complete_upload_rejects_storage_bytes_changed_during_pinning(monkeypatch):
    row = _upload_row()
    session = _Session(row)
    storage = {row.object_key: b"validated-byte"}
    monkeypatch.setattr(uploads.settings, "s3_input_prefix", "uploads")
    monkeypatch.setattr(uploads.settings, "max_upload_bytes", 1024)
    monkeypatch.setattr(uploads, "object_size", lambda key: len(storage[key]) if key in storage else None)
    monkeypatch.setattr(uploads, "validate_uploaded_file", lambda *_args: True)

    def download(key, path):
        Path(path).write_bytes(storage[key])

    def upload(local_path, key, _content_type):
        storage[key] = b"X" * len(b"validated-byte")

    monkeypatch.setattr(uploads, "download_to_path", download)
    monkeypatch.setattr(uploads, "upload_from_path", upload)

    with pytest.raises(InvalidGenerationParamsError, match="changed while being saved"):
        await uploads.complete_upload(
            uploads.CompleteUploadRequest(upload_id=row.id), user_id=row.user_id, session=session,
        )

    assert row.status == "reserved"
    assert row.validated_sha256 is None
