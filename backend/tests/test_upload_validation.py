import pytest

from app.core.exceptions import UploadValidationUnavailableError
from app.services.storage.upload_validation import validate_upload_prefix, validate_uploaded_file


@pytest.mark.parametrize(
    ("content_type", "prefix"),
    [
        ("image/png", b"\x89PNG\r\n\x1a\n"),
        ("image/jpeg", b"\xff\xd8\xff\xe0"),
        ("image/webp", b"RIFF\x00\x00\x00\x00WEBP"),
        ("image/gif", b"GIF89a"),
        ("video/mp4", b"\x00\x00\x00\x18ftypisom"),
        ("video/webm", b"\x1a\x45\xdf\xa3"),
        ("video/x-msvideo", b"RIFF\x00\x00\x00\x00AVI "),
        ("audio/wav", b"RIFF\x00\x00\x00\x00WAVE"),
        ("audio/ogg", b"OggS"),
        ("audio/mpeg", b"ID3\x04\x00\x00"),
        ("audio/mp4", b"\x00\x00\x00\x18ftypM4A "),
        ("application/vnd.openxmlformats-officedocument.presentationml.presentation", b"PK\x03\x04"),
    ],
)
def test_upload_prefix_must_match_declared_type(content_type, prefix):
    assert validate_upload_prefix(content_type, prefix)


@pytest.mark.parametrize(
    ("content_type", "prefix"),
    [
        ("image/png", b"<html>not a picture"),
        ("video/mp4", b"PK\x03\x04not a video"),
        ("audio/wav", b"\x89PNG\r\n\x1a\n"),
        ("application/vnd.openxmlformats-officedocument.presentationml.presentation", b"<html>not a deck"),
    ],
)
def test_upload_prefix_rejects_mismatched_content(content_type, prefix):
    assert not validate_upload_prefix(content_type, prefix)


def test_matching_header_does_not_accept_malformed_media(tmp_path, monkeypatch):
    import subprocess

    malformed = tmp_path / "broken.png"
    malformed.write_bytes(b"\x89PNG\r\n\x1a\nnot-a-real-image")
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *_args, **_kwargs: subprocess.CompletedProcess([], 1, stdout="", stderr="invalid"),
    )
    assert not validate_uploaded_file(str(malformed), "image/png")


def test_presentation_upload_requires_pptx_archive_structure(tmp_path):
    malformed = tmp_path / "not-a-deck.pptx"
    malformed.write_bytes(b"PK\x03\x04not-a-zip")
    assert not validate_uploaded_file(
        str(malformed),
        "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    )


def test_missing_ffprobe_is_operational_error_not_invalid_file(tmp_path, monkeypatch):
    import subprocess

    sample = tmp_path / "sample.png"
    sample.write_bytes(b"\x89PNG\r\n\x1a\n" + b"x" * 24)

    def unavailable(*_args, **_kwargs):
        raise FileNotFoundError("ffprobe")

    monkeypatch.setattr(subprocess, "run", unavailable)
    with pytest.raises(UploadValidationUnavailableError):
        validate_uploaded_file(str(sample), "image/png")
