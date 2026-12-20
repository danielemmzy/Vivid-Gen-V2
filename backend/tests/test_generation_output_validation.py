"""Provider completion requires valid media before a generation can settle."""

import pytest

from app.jobs import generation


@pytest.mark.asyncio
async def test_invalid_provider_media_is_rejected(monkeypatch):
    monkeypatch.setattr(generation, "validate_uploaded_file", lambda *_args: False)

    with pytest.raises(ValueError, match="could not be validated"):
        await generation._validate_provider_output("/tmp/output.mp4", "video/mp4", is_video=True)


@pytest.mark.asyncio
async def test_video_output_requires_positive_verified_duration(monkeypatch):
    monkeypatch.setattr(generation, "validate_uploaded_file", lambda *_args: True)

    async def no_duration(_path):
        return 0

    monkeypatch.setattr(generation, "probe_duration_seconds", no_duration)

    with pytest.raises(ValueError, match="duration could not be verified"):
        await generation._validate_provider_output("/tmp/output.mp4", "video/mp4", is_video=True)


@pytest.mark.asyncio
async def test_image_output_requires_validation_but_not_video_duration(monkeypatch):
    seen = []
    monkeypatch.setattr(
        generation,
        "validate_uploaded_file",
        lambda path, content_type: seen.append((path, content_type)) or True,
    )

    assert await generation._validate_provider_output("/tmp/output.png", "image/png", is_video=False) is None
    assert seen == [("/tmp/output.png", "image/png")]


def test_output_store_rejects_a_missing_object_after_upload(monkeypatch):
    calls = []
    monkeypatch.setattr(generation, "upload_from_path", lambda *args: calls.append(("upload", args)))
    monkeypatch.setattr(generation, "object_exists", lambda _key: False)
    monkeypatch.setattr(generation, "object_size", lambda _key: None)

    with pytest.raises(ValueError, match="not available in Vivid storage"):
        generation._publish_validated_output("/tmp/output.mp4", "outputs/gen-1.mp4", "video/mp4", 12)

    assert calls == [("upload", ("/tmp/output.mp4", "outputs/gen-1.mp4", "video/mp4"))]
