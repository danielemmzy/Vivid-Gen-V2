"""Terminal provider results adopt the exact validated published bytes."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from app.jobs import generation


class FakeSession:
    def __init__(self):
        self.commits = 0
        self.statements = []

    async def commit(self):
        self.commits += 1

    async def execute(self, statement):
        self.statements.append(str(statement))


def _row(**overrides):
    values = {
        "id": "gen-1",
        "user_id": "user-1",
        "type": "text_to_image",
        "resolution": None,
        "metadata_json": {"provider_output_url": "https://provider.test/output.png"},
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _install_fake_storage(monkeypatch, objects: dict[str, bytes], uploads: list):
    def upload(local_path, key, content_type):
        uploads.append((key, content_type))
        objects[key] = Path(local_path).read_bytes()

    monkeypatch.setattr(generation, "upload_from_path", upload)
    monkeypatch.setattr(generation, "object_exists", lambda key: key in objects)
    monkeypatch.setattr(generation, "object_size", lambda key: len(objects[key]) if key in objects else None)


def test_file_digest_binds_exact_validated_bytes(tmp_path):
    path = tmp_path / "output.png"
    payload = b"validated-image-bytes"
    path.write_bytes(payload)

    digest, size_bytes = generation._file_digest(str(path))

    assert size_bytes == len(payload)
    assert len(digest) == 64
    assert generation._validated_output_key(_row(), digest, is_video=False).endswith(f"/gen-1-{digest}.png")


def test_publish_validated_output_verifies_size_and_adopts_existing_object(monkeypatch):
    objects = {"outputs/user-1/gen-1.png": b"validated"}
    uploads = []
    _install_fake_storage(monkeypatch, objects, uploads)

    generation._publish_validated_output("/unused", "outputs/user-1/gen-1.png", "image/png", 9)

    assert uploads == []
    with pytest.raises(ValueError, match="validated size"):
        generation._publish_validated_output("/unused", "outputs/user-1/gen-1.png", "image/png", 10)


@pytest.mark.asyncio
async def test_crash_after_upload_adopts_published_identity_without_provider_redownload(tmp_path, monkeypatch):
    payload = b"validated-image-bytes"
    objects: dict[str, bytes] = {}
    uploads: list = []
    downcalls = []
    _install_fake_storage(monkeypatch, objects, uploads)

    async def fake_download(_url, local_path):
        downcalls.append(local_path)
        Path(local_path).write_bytes(payload)

    async def fake_validate(_path, _content_type, *, is_video):
        assert is_video is False
        return None

    monkeypatch.setattr(generation, "_download", fake_download)
    monkeypatch.setattr(generation, "_validate_provider_output", fake_validate)
    session = FakeSession()
    row = _row()

    publication, thumbnail = await generation._prepare_published_output(
        session, row, content_type="image/png", is_video=False,
        output_url="https://provider.test/output.png", tmpdir=str(tmp_path),
    )

    assert publication["status"] == "published"
    assert publication["sha256"] == generation.__dict__["hashlib"].sha256(payload).hexdigest()
    assert publication["size_bytes"] == len(payload)
    output_key = publication["object_key"]
    assert objects[output_key] == payload
    assert uploads == [(output_key, "image/png")]
    assert thumbnail is None
    assert session.commits == 1
    assert row.metadata_json["result_publication"]["sha256"] == publication["sha256"]

    # Simulate a crash after upload but before settlement: only the durable
    # "validated" marker survives and the provider URL is now unavailable.
    recovered_row = _row(metadata_json={"result_publication": {**publication, "status": "validated"}})
    publication, _ = await generation._prepare_published_output(
        session, recovered_row, content_type="image/png", is_video=False,
        output_url=None, tmpdir=str(tmp_path),
    )

    assert downcalls == [str(tmp_path / "image.png")]
    assert publication["status"] == "published"
    assert publication["object_key"] == output_key
    assert publication["sha256"] == generation.__dict__["hashlib"].sha256(payload).hexdigest()
    assert len(uploads) == 1


@pytest.mark.asyncio
async def test_interrupted_publication_rejects_changed_provider_bytes(tmp_path, monkeypatch):
    objects: dict[str, bytes] = {}
    uploads: list = []
    _install_fake_storage(monkeypatch, objects, uploads)

    async def fake_download(_url, local_path):
        Path(local_path).write_bytes(b"different-bytes")

    async def fake_validate(_path, _content_type, *, is_video):
        return None

    monkeypatch.setattr(generation, "_download", fake_download)
    monkeypatch.setattr(generation, "_validate_provider_output", fake_validate)
    original = b"validated-image-bytes"
    row = _row(metadata_json={
        "provider_output_url": "https://provider.test/output.png",
        "result_publication": {
            "status": "validated",
            "object_key": "outputs/user-1/gen-1-original.png",
            "content_type": "image/png",
            "sha256": "0" * 64,
            "size_bytes": len(original),
            "duration_seconds": None,
        },
    })

    with pytest.raises(ValueError, match="persisted validated result identity"):
        await generation._prepare_published_output(
            FakeSession(), row, content_type="image/png", is_video=False,
            output_url="https://provider.test/output.png", tmpdir=str(tmp_path),
        )
    assert uploads == []
