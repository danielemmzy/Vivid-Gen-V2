"""Bounded format checks for user-uploaded files before they enter a workflow."""

import subprocess
import zipfile
from pathlib import Path

from app.core.config import settings
from app.core.exceptions import UploadValidationUnavailableError


def validate_upload_prefix(content_type: str, prefix: bytes) -> bool:
    if content_type == "image/png":
        return prefix.startswith(b"\x89PNG\r\n\x1a\n")
    if content_type == "image/jpeg":
        return prefix.startswith(b"\xff\xd8\xff")
    if content_type == "image/webp":
        return len(prefix) >= 12 and prefix[:4] == b"RIFF" and prefix[8:12] == b"WEBP"
    if content_type == "image/gif":
        return prefix.startswith((b"GIF87a", b"GIF89a"))
    if content_type in {"video/mp4", "video/quicktime", "audio/mp4", "audio/x-m4a"}:
        if len(prefix) < 12 or prefix[4:8] != b"ftyp":
            return False
        brand = prefix[8:12]
        if content_type == "video/quicktime":
            return brand == b"qt  "
        if content_type in {"audio/mp4", "audio/x-m4a"}:
            return brand in {b"M4A ", b"M4B ", b"mp42", b"isom"}
        return brand != b"qt  "
    if content_type in {"video/webm", "video/x-matroska"}:
        return prefix.startswith(b"\x1a\x45\xdf\xa3")
    if content_type == "video/x-msvideo":
        return len(prefix) >= 12 and prefix[:4] == b"RIFF" and prefix[8:12] == b"AVI "
    if content_type in {"audio/wav", "audio/x-wav"}:
        return len(prefix) >= 12 and prefix[:4] == b"RIFF" and prefix[8:12] == b"WAVE"
    if content_type == "audio/ogg":
        return prefix.startswith(b"OggS")
    if content_type in {"audio/mpeg", "audio/mp3"}:
        return prefix.startswith(b"ID3") or (len(prefix) >= 2 and prefix[0] == 0xFF and (prefix[1] & 0xE0) == 0xE0)
    if content_type == "audio/aac":
        return len(prefix) >= 2 and prefix[0] == 0xFF and (prefix[1] & 0xF6) == 0xF0
    if content_type == "application/vnd.openxmlformats-officedocument.presentationml.presentation":
        return prefix.startswith(b"PK\x03\x04")
    return False


def validate_uploaded_file(path: str, content_type: str) -> bool:
    """Check file contents with container signatures and a local parser.

    This does not establish that media is safe for every codec or renderer;
    it rejects MIME spoofing and malformed containers before accepting assets.
    """
    local_path = Path(path)
    try:
        with local_path.open("rb") as file:
            prefix = file.read(64)
    except OSError:
        return False
    if not validate_upload_prefix(content_type, prefix):
        return False

    if content_type == "application/vnd.openxmlformats-officedocument.presentationml.presentation":
        try:
            with zipfile.ZipFile(local_path) as archive:
                names = set(archive.namelist())
                return (
                    "[Content_Types].xml" in names
                    and "ppt/presentation.xml" in names
                    and archive.testzip() is None
                )
        except (OSError, zipfile.BadZipFile):
            return False

    try:
        result = subprocess.run(
            [settings.ffprobe_bin, "-v", "error", "-show_entries", "stream=codec_type", "-of", "json", str(local_path)],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        # Missing or unavailable local validation tooling must fail closed,
        # but it is an operational error rather than evidence against the file.
        raise UploadValidationUnavailableError(
            "File validation is temporarily unavailable. Keep this upload and try again later."
        ) from exc
    if result.returncode != 0:
        return False
    import json

    streams = json.loads(result.stdout).get("streams") or []
    stream_types = {stream.get("codec_type") for stream in streams}
    if content_type.startswith(("image/", "video/")):
        return "video" in stream_types
    if content_type.startswith("audio/"):
        return "audio" in stream_types
    return False
