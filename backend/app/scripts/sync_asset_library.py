"""Validate the built-in asset pack and publish it to the storage `library/` prefix.

The manifest is the source of truth and the media is addressed by hash, so
"syncing" is deliberately boring: verify each file really is what the manifest
says, then copy it to `library/{asset_id}/{sha256[:12]}.{format}` only if that
exact key is not already there. Nothing is ever deleted, renamed, or patched in
place, which is what makes a second run a no-op.

Usage (from `backend/`):

    python -m app.scripts.sync_asset_library              # dry run (default)
    python -m app.scripts.sync_asset_library --check      # read-only: are the keys present?
    python -m app.scripts.sync_asset_library --upload     # publish missing keys
    python -m app.scripts.sync_asset_library --json
    python -m app.scripts.sync_asset_library --stage path/to/pack

Safety rules encoded here:

- the default mode touches no storage at all, so validation can run in CI and on
  a laptop with no credentials;
- `--upload` is explicit and refuses to run when it cannot verify the pack;
- no code path calls a delete, so user uploads and previously published keys
  survive a bad manifest;
- licence records are re-checked rather than trusted: an entry without a
  commercial-use clearance or without the attribution/URL its licence kind
  requires never reaches storage.

Validation is standard-library only (plus `ffprobe` for MP3, if the pack ever
ships one) so this runs anywhere the backend does; Pillow is not a declared
dependency and is not imported here.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import wave
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from pydantic import ValidationError

from app.core.config import settings
from app.services.asset_library.catalog import MANIFEST_PATH, library_key
from app.services.asset_library.schema import AssetEntry, Manifest

Mode = Literal["dry-run", "check", "upload"]
Action = Literal["planned", "exists", "created", "invalid", "failed"]

MB = 1024 * 1024
#: A single library file is never anywhere near the 200 MB user-upload ceiling.
#: Keeping the library far below it means a corrupt or swapped file is caught
#: by size before it is hashed.
MAX_LIBRARY_ASSET_BYTES = 16 * MB
#: Round-tripping a 1920×1080 WebP or a short WAV must not drift more than this
#: when re-measured from the file header.
DURATION_TOLERANCE_SECONDS = 0.05

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


@dataclass
class AssetReport:
    asset_id: str
    key: str | None
    action: Action
    size_bytes: int | None = None
    detail: str | None = None


@dataclass
class PackReport:
    mode: Mode
    manifest: str
    root: str
    version: str | None = None
    total: int = 0
    valid: int = 0
    invalid: int = 0
    missing_keys: list[str] = field(default_factory=list)
    assets: list[AssetReport] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        if self.errors or self.invalid:
            return False
        if self.mode == "check":
            return not self.missing_keys
        return all(asset.action != "failed" for asset in self.assets)

    def to_dict(self) -> dict:
        return {
            "mode": self.mode,
            "manifest": self.manifest,
            "root": self.root,
            "version": self.version,
            "total": self.total,
            "valid": self.valid,
            "invalid": self.invalid,
            "ok": self.ok,
            "missing_keys": sorted(self.missing_keys),
            "errors": self.errors,
            "assets": [
                {
                    "id": asset.asset_id,
                    "key": asset.key,
                    "action": asset.action,
                    "size_bytes": asset.size_bytes,
                    "detail": asset.detail,
                }
                for asset in self.assets
            ],
        }


@dataclass(frozen=True)
class Storage:
    """Minimal storage surface, injected so tests never need boto3 or S3."""

    exists: Callable[[str], bool]
    upload: Callable[[str, str, str], None]  # local_path, key, content_type


def s3_storage() -> Storage:
    """Adapter over the application's S3 helpers (imported lazily, no I/O)."""
    from app.services.storage import s3

    return Storage(
        exists=s3.object_exists,
        upload=lambda local_path, key, content_type: s3.upload_from_path(
            local_path, key, content_type
        ),
    )


# --------------------------------------------------------------------------- #
# file probing (no Pillow)
# --------------------------------------------------------------------------- #
def _webp_size(data: bytes) -> tuple[int, int]:
    if len(data) < 30 or data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        raise ValueError("not a RIFF/WebP file")
    chunk = data[12:16]
    if chunk == b"VP8X":
        width = int.from_bytes(data[24:27], "little") + 1
        height = int.from_bytes(data[27:30], "little") + 1
        return width, height
    if chunk == b"VP8L":
        if data[20] != 0x2F:
            raise ValueError("bad VP8L signature")
        bits = int.from_bytes(data[21:25], "little")
        return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
    if chunk == b"VP8 ":
        if data[23:26] != b"\x9d\x01\x2a":
            raise ValueError("bad VP8 start code")
        return (
            int.from_bytes(data[26:28], "little") & 0x3FFF,
            int.from_bytes(data[28:30], "little") & 0x3FFF,
        )
    raise ValueError(f"unsupported WebP chunk {chunk!r}")


def _png_size(data: bytes) -> tuple[int, int]:
    if data[:8] != _PNG_SIGNATURE or data[12:16] != b"IHDR":
        raise ValueError("not a PNG file")
    return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")


def _raster_size(path: Path, fmt: str) -> tuple[int, int]:
    with path.open("rb") as handle:
        head = handle.read(64)
        if fmt == "webp":
            size = _webp_size(head)
        elif fmt == "png":
            size = _png_size(head)
        else:  # schema rejects this before we get here
            raise ValueError(f"unsupported raster format {fmt!r}")
        if len(head) < 30 or size[0] <= 0 or size[1] <= 0:
            raise ValueError("truncated or empty image header")
        return size


def _wav_duration(path: Path) -> float:
    with wave.open(str(path), "rb") as handle:
        if handle.getnchannels() not in (1, 2):
            raise ValueError(f"unsupported channel count {handle.getnchannels()}")
        if handle.getsampwidth() not in (1, 2, 3, 4):
            raise ValueError(f"unsupported sample width {handle.getsampwidth()}")
        frames, rate = handle.getnframes(), handle.getframerate()
        if rate <= 0 or frames <= 0:
            raise ValueError("empty WAV payload")
        return frames / rate


def _mp3_duration(path: Path) -> float:
    """MP3 length needs a real decoder; refuse to guess when ffprobe is absent."""
    binary = shutil.which("ffprobe")
    if binary is None:
        raise ValueError(
            "mp3 duration cannot be verified without ffprobe "
            "(ship WAV, or install ffprobe in the syncing environment)"
        )
    completed = subprocess.run(
        [
            binary, "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0:
        raise ValueError(f"ffprobe failed: {completed.stderr.strip()[:200]}")
    try:
        return float(completed.stdout.strip())
    except ValueError as exc:
        raise ValueError(f"ffprobe returned unparsable duration {completed.stdout!r}") from exc


def _audio_duration(path: Path, fmt: str) -> float:
    if fmt == "wav":
        return _wav_duration(path)
    if fmt == "mp3":
        return _mp3_duration(path)
    raise ValueError(f"unsupported audio format {fmt!r}")


def _sniff(path: Path, fmt: str) -> str | None:
    """Return a problem string when the leading bytes contradict `fmt`."""
    with path.open("rb") as handle:
        head = handle.read(16)
    if fmt in ("webp", "wav"):
        if head[:4] != b"RIFF" or head[8:12] != (b"WEBP" if fmt == "webp" else b"WAVE"):
            return f"file is not a {fmt.upper()} container"
        return None
    if fmt == "png":
        return None if head.startswith(_PNG_SIGNATURE) else "file is not a PNG"
    if fmt == "mp3":
        if head[:3] == b"ID3" or (head[0] == 0xFF and head[1] & 0xE0 == 0xE0):
            return None
        return "file is not an MP3 frame stream"
    return f"unsupported format {fmt!r}"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


# --------------------------------------------------------------------------- #
# validation
# --------------------------------------------------------------------------- #
def _licence_problems(entry: AssetEntry) -> list[str]:
    """Distribution gate, stricter than the schema's own licence policy.

    The schema already refuses `commercial_use: false`; this repeats the check
    because a manifest is an external file and the sync script is the last place
    a licence problem can be caught before media is published.
    """
    problems: list[str] = []
    licence = entry.license
    if not licence.commercial_use:
        problems.append("licence is not cleared for commercial use")
    if licence.kind == "original":
        if not (licence.attribution or "").strip():
            problems.append("original assets must record their creator (attribution)")
    else:
        if not (licence.url or "").strip():
            problems.append(f"{licence.kind} assets must record the licence URL")
        if licence.kind == "cc_by" and not (licence.attribution or "").strip():
            problems.append("cc_by assets must record attribution")
    return problems


def _resolve_media(root: Path, entry: AssetEntry) -> Path:
    """Resolve `media.path` and refuse anything escaping the pack directory."""
    candidate = (root / entry.media.path).resolve()
    try:
        candidate.relative_to(root.resolve())
    except ValueError as exc:
        raise ValueError(f"media path escapes the pack root: {entry.media.path}") from exc
    return candidate


def _validate_entry(root: Path, entry: AssetEntry, max_bytes: int) -> list[str]:
    problems = _licence_problems(entry)
    try:
        path = _resolve_media(root, entry)
    except ValueError as exc:
        return [*problems, str(exc)]
    if not path.is_file():
        return [*problems, f"file missing: {entry.media.path}"]

    size = path.stat().st_size
    if size == 0:
        return [*problems, "file is empty"]
    if size > max_bytes:
        problems.append(
            f"file is {size / MB:.1f} MB, over the {max_bytes / MB:.0f} MB library cap"
        )
    if size > settings.max_upload_bytes:
        problems.append("file exceeds settings.max_upload_bytes")

    actual = _sha256(path)
    if actual != entry.media.sha256:
        problems.append(
            f"sha256 drift: manifest {entry.media.sha256[:12]}…, file {actual[:12]}…"
        )

    mismatch = _sniff(path, entry.media.format)
    if mismatch:
        problems.append(mismatch)

    if entry.render_kind == "audio":
        try:
            duration = _audio_duration(path, entry.media.format)
        except (ValueError, wave.Error, OSError) as exc:
            problems.append(f"unreadable audio: {exc}")
        else:
            declared = entry.media.duration_seconds or 0.0
            if abs(duration - declared) > DURATION_TOLERANCE_SECONDS:
                problems.append(
                    f"duration drift: manifest {declared:.3f}s, file {duration:.3f}s"
                )
    else:
        try:
            width, height = _raster_size(path, entry.media.format)
        except (ValueError, OSError) as exc:
            problems.append(f"unreadable image: {exc}")
        else:
            if (width, height) != (entry.media.width, entry.media.height):
                problems.append(
                    "dimension drift: manifest "
                    f"{entry.media.width}×{entry.media.height}, file {width}×{height}"
                )
    return problems


def load_pack(
    manifest_path: Path, root: Path | None = None, *, max_bytes: int = MAX_LIBRARY_ASSET_BYTES
) -> tuple[Manifest | None, list[AssetReport], list[str]]:
    """Validate the manifest and every file it points at."""
    manifest_root = (root or manifest_path.parent).resolve()
    try:
        raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return None, [], [f"cannot read manifest: {exc}"]

    try:
        manifest = Manifest.model_validate(raw)
    except ValidationError as exc:
        errors = [
            f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}"
            for error in exc.errors()
        ]
        return None, [], [f"manifest is invalid: {error}" for error in errors]

    reports: list[AssetReport] = []
    for entry in manifest.assets:
        problems = _validate_entry(manifest_root, entry, max_bytes)
        reports.append(
            AssetReport(
                asset_id=entry.id,
                key=library_key(entry),
                action="invalid" if problems else "planned",
                detail="; ".join(problems) if problems else None,
            )
        )
    return manifest, reports, []


# --------------------------------------------------------------------------- #
# sync
# --------------------------------------------------------------------------- #
def sync_pack(
    manifest_path: Path = MANIFEST_PATH,
    *,
    root: Path | None = None,
    mode: Mode = "dry-run",
    storage: Storage | None = None,
    max_bytes: int = MAX_LIBRARY_ASSET_BYTES,
) -> PackReport:
    """Validate and, when asked and safe, publish. Never deletes anything."""
    manifest_root = (root or manifest_path.parent).resolve()
    report = PackReport(mode=mode, manifest=str(manifest_path), root=str(manifest_root))
    manifest, assets, errors = load_pack(manifest_path, manifest_root, max_bytes=max_bytes)
    report.errors.extend(errors)
    if manifest is None:
        return report

    report.version = manifest.version
    report.total = len(manifest.assets)
    report.invalid = sum(1 for asset in assets if asset.action == "invalid")
    report.valid = report.total - report.invalid
    report.assets = assets

    if mode == "dry-run" or report.invalid:
        return report

    store = storage or s3_storage()
    if mode == "check":
        for asset in assets:
            assert asset.key is not None
            try:
                present = store.exists(asset.key)
            except Exception as exc:  # noqa: BLE001 - reported per asset, never swallowed
                asset.action = "failed"
                asset.detail = f"existence check failed: {exc}"
                continue
            if not present:
                report.missing_keys.append(asset.key)
                asset.action = "invalid"
                asset.detail = "key missing from storage"
            else:
                asset.action = "exists"
        return report

    for entry, asset in zip(manifest.assets, assets, strict=True):
        assert asset.key is not None
        path = _resolve_media(manifest_root, entry)
        asset.size_bytes = path.stat().st_size
        try:
            if store.exists(asset.key):
                asset.action = "exists"
                asset.detail = "already published at this key"
                continue
            store.upload(str(path), asset.key, entry.mime_type)
        except Exception as exc:  # noqa: BLE001 - one bad asset must not abort the run
            asset.action = "failed"
            asset.detail = f"{type(exc).__name__}: {exc}"
        else:
            asset.action = "created"
    return report


# --------------------------------------------------------------------------- #
# cli
# --------------------------------------------------------------------------- #
def _print_report(report: PackReport) -> None:
    counts: dict[str, int] = {}
    for asset in report.assets:
        counts[asset.action] = counts.get(asset.action, 0) + 1
    summary = ", ".join(f"{name}={count}" for name, count in sorted(counts.items()))
    print(
        f"{report.mode}: {report.total} entries, {report.valid} valid, "
        f"{report.invalid} invalid [{summary}]"
    )
    for error in report.errors:
        print(f"  error: {error}", file=sys.stderr)
    for asset in report.assets:
        if asset.action in ("invalid", "failed"):
            print(f"  {asset.asset_id}: {asset.detail}", file=sys.stderr)
    if report.mode == "dry-run" and report.total:
        print("  no storage was touched; re-run with --upload to publish missing keys")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--manifest", type=Path, default=MANIFEST_PATH, help="manifest to validate"
    )
    parser.add_argument(
        "--stage", type=Path, default=None,
        help="pack directory to resolve media from and (unless --manifest) manifest.json within",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="read-only: verify keys exist in storage")
    mode.add_argument("--upload", action="store_true", help="publish keys that are missing")
    parser.add_argument("--json", action="store_true", help="print the report as JSON")
    args = parser.parse_args(argv)

    manifest_path = args.manifest
    root = None
    if args.stage is not None:
        stage = args.stage.resolve()
        if not stage.is_dir():
            parser.error(f"--stage is not a directory: {stage}")
        root = stage
        if args.manifest == MANIFEST_PATH:
            manifest_path = stage / "manifest.json"

    resolved_mode: Mode = "upload" if args.upload else "check" if args.check else "dry-run"
    report = sync_pack(manifest_path, root=root, mode=resolved_mode)

    if args.json:
        print(json.dumps(report.to_dict(), indent=2, sort_keys=True))
    else:
        _print_report(report)
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
