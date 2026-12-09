"""`sync_asset_library` validation, licence gating, and idempotent publishing.

Every pack under test is built in `tmp_path` except the one test that checks the
committed catalog, so nothing here writes to the repository, S3, or user data.
Storage is a fake: the sync contract is "exists then upload", which is exactly
what the fake records.
"""
from __future__ import annotations

import io
import json
import struct
import wave
import zlib
from hashlib import sha256
from pathlib import Path

import pytest

from app.scripts import sync_asset_library as sync
from app.services.asset_library.catalog import MANIFEST_PATH
from app.services.storage import s3 as s3_module

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


# --------------------------------------------------------------------------- #
# pack fixtures
# --------------------------------------------------------------------------- #
def png_bytes(width: int = 8, height: int = 8, colour: tuple[int, int, int] = (90, 120, 160)) -> bytes:
    rows = b"".join(b"\x00" + bytes(colour) * width for _ in range(height))

    def chunk(tag: bytes, payload: bytes) -> bytes:
        return (
            struct.pack(">I", len(payload))
            + tag
            + payload
            + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF)
        )

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        PNG_SIGNATURE
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
    )


def wav_bytes(seconds: float = 0.25, rate: int = 8000) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(1)
        handle.setframerate(rate)
        handle.setsampwidth(2)
        handle.writeframes(b"\x00\x00" * int(rate * seconds))
    return buffer.getvalue()


ORIGINAL_LICENCE = {
    "kind": "original",
    "commercial_use": True,
    "attribution": "Vivid Gen",
    "url": None,
}


def raster_item(
    asset_id: str = "lib_test_badge_01",
    *,
    data: bytes | None = None,
    width: int = 8,
    height: int = 8,
    fmt: str = "png",
    license: dict | None = None,
    **overrides,
) -> tuple[str, bytes, dict]:
    """One pack item: relative path, the exact bytes to write, and its entry."""
    payload = png_bytes(width, height) if data is None else data
    path = f"raster/{asset_id}.{fmt}"
    entry = {
        "id": asset_id,
        "category": "badges_cta",
        "title": "Test badge",
        "tags": ["test"],
        "tier": "free",
        "render_kind": "raster_overlay",
        "capabilities": ["raster_overlay"],
        "media": {
            "path": path,
            "format": fmt,
            "sha256": sha256(payload).hexdigest(),
            "width": width,
            "height": height,
        },
        "license": license or dict(ORIGINAL_LICENCE),
        "defaults": {"position": "bottom_right", "size": "md", "opacity": 1.0},
        "text_slot": None,
        "featured_in_editor": False,
        "deprecated": False,
    }
    entry.update(overrides)
    return path, payload, entry


def audio_item(
    asset_id: str = "lib_test_sfx_01", *, seconds: float = 0.25, data: bytes | None = None
) -> tuple[str, bytes, dict]:
    payload = wav_bytes(seconds) if data is None else data
    path = f"audio/{asset_id}.wav"
    entry = {
        "id": asset_id,
        "category": "music_sfx",
        "title": "Test tone",
        "tags": ["sfx"],
        "tier": "free",
        "render_kind": "audio",
        "capabilities": ["audio"],
        "media": {
            "path": path,
            "format": "wav",
            "sha256": sha256(payload).hexdigest(),
            "duration_seconds": seconds,
        },
        "license": dict(ORIGINAL_LICENCE),
        "defaults": {"position": "bottom_right", "size": "md", "opacity": 1.0},
        "text_slot": None,
        "featured_in_editor": False,
        "deprecated": False,
    }
    return path, payload, entry


def write_pack(
    root: Path, items: list[tuple[str, bytes, dict]], *, version: str = "2026.11.1"
) -> Path:
    """Write `root/raster|audio/*` plus `root/manifest.json`; return the manifest."""
    root.mkdir(parents=True, exist_ok=True)
    for relative, payload, _entry in items:
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(payload)
    manifest = root / "manifest.json"
    manifest.write_text(
        json.dumps({"version": version, "assets": [entry for _, _, entry in items]}, indent=2),
        encoding="utf-8",
    )
    return manifest


class FakeStorage:
    """Records what the sync asked for; never touches a network."""

    def __init__(self, present: set[str] | None = None, fail_on: set[str] | None = None) -> None:
        self.keys: set[str] = set(present or ())
        self.uploads: list[tuple[str, str, str]] = []
        self.fail_on = set(fail_on or ())
        self.checks: list[str] = []

    def exists(self, key: str) -> bool:
        self.checks.append(key)
        return key in self.keys

    def upload(self, local_path: str, key: str, content_type: str) -> None:
        if key in self.fail_on:
            raise RuntimeError("simulated S3 failure")
        self.uploads.append((local_path, key, content_type))
        self.keys.add(key)

    @property
    def adapter(self) -> sync.Storage:
        return sync.Storage(exists=self.exists, upload=self.upload)


@pytest.fixture
def pack(tmp_path: Path) -> tuple[Path, FakeStorage]:
    manifest = write_pack(
        tmp_path / "pack",
        [raster_item("lib_test_badge_01"), audio_item("lib_test_sfx_01")],
    )
    return manifest, FakeStorage()


def actions(report: sync.PackReport) -> dict[str, str]:
    return {asset.asset_id: asset.action for asset in report.assets}


# --------------------------------------------------------------------------- #
# the committed catalog
# --------------------------------------------------------------------------- #
def test_committed_pack_validates_with_real_files() -> None:
    report = sync.sync_pack(MANIFEST_PATH, mode="dry-run")
    assert report.errors == []
    assert report.total == 38
    assert report.invalid == 0
    assert {asset.action for asset in report.assets} == {"planned"}
    # Every entry must have produced a content-addressed key and a real size.
    assert all(asset.key and asset.key.startswith("library/lib_") for asset in report.assets)


def test_committed_pack_is_dry_run_by_default_and_never_imports_s3(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def explode() -> sync.Storage:  # pragma: no cover - must not be reached
        raise AssertionError("dry run must not construct a storage adapter")

    monkeypatch.setattr(sync, "s3_storage", explode)
    report = sync.sync_pack(MANIFEST_PATH)
    assert report.mode == "dry-run"
    assert report.ok


# --------------------------------------------------------------------------- #
# validation failures
# --------------------------------------------------------------------------- #
def test_valid_pack_plans_every_asset(pack: tuple[Path, FakeStorage]) -> None:
    manifest, _ = pack
    report = sync.sync_pack(manifest)
    assert report.ok
    assert report.total == 2
    assert report.valid == 2
    assert actions(report) == {"lib_test_badge_01": "planned", "lib_test_sfx_01": "planned"}
    badge = next(a for a in report.assets if a.asset_id == "lib_test_badge_01")
    assert badge.key.startswith("library/lib_test_badge_01/")


def test_missing_file_is_reported(pack: tuple[Path, FakeStorage]) -> None:
    manifest, _ = pack
    (manifest.parent / "audio/lib_test_sfx_01.wav").unlink()
    report = sync.sync_pack(manifest)
    assert not report.ok
    assert report.invalid == 1
    assert actions(report)["lib_test_sfx_01"] == "invalid"
    assert "file missing" in (report.assets[1].detail or "")


def test_hash_drift_is_reported(pack: tuple[Path, FakeStorage]) -> None:
    manifest, _ = pack
    (manifest.parent / "raster/lib_test_badge_01.png").write_bytes(png_bytes(8, 8, (1, 2, 3)))
    report = sync.sync_pack(manifest)
    assert not report.ok
    assert "sha256 drift" in (report.assets[0].detail or "")


def test_oversized_file_is_rejected(pack: tuple[Path, FakeStorage]) -> None:
    manifest, _ = pack
    report = sync.sync_pack(manifest, max_bytes=64)
    assert not report.ok
    assert report.invalid == 2
    assert "library cap" in (report.assets[0].detail or "")


def test_magic_bytes_must_match_the_declared_format(tmp_path: Path) -> None:
    # Declared as WebP, but the bytes on disk are a PNG (the classic
    # "renamed extension" mistake this check exists to catch).
    item = raster_item("lib_test_frame_01", fmt="webp", data=png_bytes())
    manifest = write_pack(tmp_path / "pack", [item])
    report = sync.sync_pack(manifest)
    assert not report.ok
    detail = report.assets[0].detail or ""
    assert "not a WEBP container" in detail


def test_truncated_image_header_is_rejected(tmp_path: Path) -> None:
    item = raster_item("lib_test_frame_02", fmt="png", data=png_bytes(32, 32)[:20])
    manifest = write_pack(tmp_path / "pack", [item])
    report = sync.sync_pack(manifest)
    assert not report.ok
    assert "unreadable image" in (report.assets[0].detail or "")


def test_dimension_drift_is_rejected(tmp_path: Path) -> None:
    item = raster_item("lib_test_badge_02", width=8, height=8)
    _path, _payload, entry = item
    entry["media"]["width"] = 640
    manifest = write_pack(tmp_path / "pack", [(item[0], item[1], entry)])
    report = sync.sync_pack(manifest)
    assert not report.ok
    assert "dimension drift" in (report.assets[0].detail or "")


def test_duration_drift_is_rejected(tmp_path: Path) -> None:
    item = audio_item("lib_test_sfx_02", seconds=0.5)
    _path, _payload, entry = item
    entry["media"]["duration_seconds"] = 3.0
    manifest = write_pack(tmp_path / "pack", [(item[0], item[1], entry)])
    report = sync.sync_pack(manifest)
    assert not report.ok
    assert "duration drift" in (report.assets[0].detail or "")


def test_empty_file_is_rejected(tmp_path: Path) -> None:
    item = raster_item("lib_test_badge_03", data=b"")
    manifest = write_pack(tmp_path / "pack", [item])
    report = sync.sync_pack(manifest)
    assert not report.ok
    assert "empty" in (report.assets[0].detail or "")


def test_media_path_cannot_escape_the_pack_root(tmp_path: Path) -> None:
    outside = tmp_path / "outside.png"
    outside.write_bytes(png_bytes())
    item = raster_item("lib_test_badge_04")
    _path, _payload, entry = item
    entry["media"]["path"] = "raster/../../outside.png"
    manifest = write_pack(tmp_path / "pack", [(item[0], item[1], entry)])
    report = sync.sync_pack(manifest)
    assert not report.ok
    # The schema rejects traversal before the file layer ever runs.
    assert any("media.path" in error for error in report.errors)


# --------------------------------------------------------------------------- #
# manifest-level failures
# --------------------------------------------------------------------------- #
def test_duplicate_ids_are_rejected(tmp_path: Path) -> None:
    first = raster_item("lib_test_badge_05")
    second = raster_item("lib_test_badge_05")
    manifest = write_pack(tmp_path / "pack", [first, second])
    report = sync.sync_pack(manifest)
    assert not report.ok
    assert any("duplicate" in error for error in report.errors)


def test_duplicate_media_paths_are_rejected(tmp_path: Path) -> None:
    first = raster_item("lib_test_badge_06")
    second = raster_item("lib_test_badge_07")
    _path, _payload, entry = second
    entry["media"]["path"] = first[2]["media"]["path"]
    manifest = write_pack(tmp_path / "pack", [first, (second[0], second[1], entry)])
    report = sync.sync_pack(manifest)
    assert not report.ok
    assert any("duplicate" in error for error in report.errors)


def test_pending_review_status_cannot_enter_the_manifest(tmp_path: Path) -> None:
    item = raster_item("lib_test_badge_08", review_status="pending_review")
    manifest = write_pack(tmp_path / "pack", [item])
    report = sync.sync_pack(manifest)
    assert not report.ok
    assert any("review_status" in error for error in report.errors)


def test_non_commercial_licence_is_rejected(tmp_path: Path) -> None:
    licence = {**ORIGINAL_LICENCE, "commercial_use": False}
    item = raster_item("lib_test_badge_09", license=licence)
    manifest = write_pack(tmp_path / "pack", [item])
    report = sync.sync_pack(manifest)
    assert not report.ok
    assert any("commercial use" in error for error in report.errors)


def test_stock_licence_without_its_url_is_rejected(tmp_path: Path) -> None:
    licence = {"kind": "cc0", "commercial_use": True, "attribution": None, "url": None}
    item = raster_item("lib_test_badge_10", license=licence)
    manifest = write_pack(tmp_path / "pack", [item])
    report = sync.sync_pack(manifest)
    assert not report.ok
    assert "must record the licence URL" in (report.assets[0].detail or "")


def test_cc_by_without_attribution_is_rejected(tmp_path: Path) -> None:
    licence = {"kind": "cc_by", "commercial_use": True, "attribution": "", "url": "https://example.org/by/4.0/"}
    item = raster_item("lib_test_badge_11", license=licence)
    manifest = write_pack(tmp_path / "pack", [item])
    report = sync.sync_pack(manifest)
    assert not report.ok
    assert any("attribution" in error for error in report.errors)


def test_original_without_a_recorded_creator_is_rejected(tmp_path: Path) -> None:
    licence = {"kind": "original", "commercial_use": True, "attribution": "  ", "url": None}
    item = raster_item("lib_test_badge_12", license=licence)
    manifest = write_pack(tmp_path / "pack", [item])
    report = sync.sync_pack(manifest)
    assert not report.ok
    assert "creator" in (report.assets[0].detail or "")


def test_unreadable_manifest_is_reported(tmp_path: Path) -> None:
    manifest = tmp_path / "pack" / "manifest.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text("{not json", encoding="utf-8")
    report = sync.sync_pack(manifest)
    assert not report.ok
    assert any("cannot read manifest" in error for error in report.errors)


# --------------------------------------------------------------------------- #
# publishing
# --------------------------------------------------------------------------- #
def test_upload_publishes_missing_keys_and_is_idempotent(pack: tuple[Path, FakeStorage]) -> None:
    manifest, storage = pack
    first = sync.sync_pack(manifest, mode="upload", storage=storage.adapter)
    assert first.ok
    assert actions(first) == {"lib_test_badge_01": "created", "lib_test_sfx_01": "created"}
    assert len(storage.uploads) == 2
    content_types = {key.rsplit("/", 1)[0]: mime for _path, key, mime in storage.uploads}
    assert content_types["library/lib_test_badge_01"] == "image/png"
    assert content_types["library/lib_test_sfx_01"] == "audio/wav"

    second = sync.sync_pack(manifest, mode="upload", storage=storage.adapter)
    assert second.ok
    assert actions(second) == {"lib_test_badge_01": "exists", "lib_test_sfx_01": "exists"}
    # A second run must not duplicate a single object.
    assert len(storage.uploads) == 2
    assert len(storage.keys) == 2


def test_a_changed_file_publishes_a_new_key_and_keeps_the_old_one(
    tmp_path: Path,
) -> None:
    storage = FakeStorage()
    root = tmp_path / "pack"
    original = raster_item("lib_test_badge_13")
    sync.sync_pack(write_pack(root, [original]), mode="upload", storage=storage.adapter)
    (old_key,) = storage.keys

    # Replace the media; the manifest hash is recomputed for the new bytes.
    changed = raster_item("lib_test_badge_13", data=png_bytes(9, 9, (10, 20, 30)), width=9, height=9)
    manifest = write_pack(root, [changed])
    report = sync.sync_pack(manifest, mode="upload", storage=storage.adapter)
    assert report.ok
    assert actions(report) == {"lib_test_badge_13": "created"}
    assert old_key in storage.keys  # never deleted
    assert len(storage.keys) == 2


def test_upload_failure_is_reported_without_aborting_the_run(pack: tuple[Path, FakeStorage]) -> None:
    manifest, storage = pack
    failing = next(
        asset.key for asset in sync.sync_pack(manifest).assets
        if asset.asset_id == "lib_test_badge_01"
    )
    assert failing is not None
    storage.fail_on = {failing}
    report = sync.sync_pack(manifest, mode="upload", storage=storage.adapter)
    assert not report.ok
    assert actions(report)["lib_test_badge_01"] == "failed"
    badge = next(asset for asset in report.assets if asset.asset_id == "lib_test_badge_01")
    assert "simulated S3 failure" in (badge.detail or "")
    # The other asset still published.
    assert actions(report)["lib_test_sfx_01"] == "created"


def test_invalid_pack_never_touches_storage(pack: tuple[Path, FakeStorage]) -> None:
    manifest, storage = pack
    (manifest.parent / "raster/lib_test_badge_01.png").unlink()
    report = sync.sync_pack(manifest, mode="upload", storage=storage.adapter)
    assert not report.ok
    assert storage.uploads == []
    assert storage.checks == []


def test_check_mode_reports_missing_keys(pack: tuple[Path, FakeStorage]) -> None:
    manifest, storage = pack
    sync.sync_pack(manifest, mode="upload", storage=storage.adapter)
    (presented,) = list(storage.keys)[:1]
    storage.keys = {presented}

    report = sync.sync_pack(manifest, mode="check", storage=storage.adapter)
    assert not report.ok
    assert len(report.missing_keys) == 1
    assert report.assets[0].action in ("exists", "invalid")


def test_check_mode_passes_when_every_key_exists(pack: tuple[Path, FakeStorage]) -> None:
    manifest, storage = pack
    sync.sync_pack(manifest, mode="upload", storage=storage.adapter)
    report = sync.sync_pack(manifest, mode="check", storage=storage.adapter)
    assert report.ok
    assert report.missing_keys == []


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def test_cli_dry_run_prints_a_summary(
    pack: tuple[Path, FakeStorage], capsys: pytest.CaptureFixture[str]
) -> None:
    manifest, _ = pack
    assert sync.main(["--manifest", str(manifest)]) == 0
    out = capsys.readouterr().out
    assert "dry-run: 2 entries, 2 valid, 0 invalid" in out
    assert "no storage was touched" in out


def test_cli_json_reports_every_asset(
    pack: tuple[Path, FakeStorage], capsys: pytest.CaptureFixture[str]
) -> None:
    manifest, _ = pack
    assert sync.main(["--manifest", str(manifest), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["mode"] == "dry-run"
    assert payload["ok"] is True
    assert {asset["id"] for asset in payload["assets"]} == {"lib_test_badge_01", "lib_test_sfx_01"}


def test_cli_returns_non_zero_for_an_invalid_pack(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    item = raster_item("lib_test_badge_14", fmt="webp", data=png_bytes())
    manifest = write_pack(tmp_path / "pack", [item])
    assert sync.main(["--manifest", str(manifest)]) == 1
    captured = capsys.readouterr()
    assert "1 invalid" in captured.out
    assert "not a WEBP container" in captured.err


def test_cli_stage_directory_supplies_manifest_and_media(
    pack: tuple[Path, FakeStorage], capsys: pytest.CaptureFixture[str]
) -> None:
    manifest, _ = pack
    assert sync.main(["--stage", str(manifest.parent)]) == 0
    assert "2 valid" in capsys.readouterr().out


def test_cli_rejects_a_missing_stage_directory(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as excinfo:
        sync.main(["--stage", str(tmp_path / "nope")])
    assert excinfo.value.code == 2


# --------------------------------------------------------------------------- #
# safety
# --------------------------------------------------------------------------- #
def test_storage_contract_has_no_delete_capability() -> None:
    # The only way to lose a user upload would be a delete call; the adapter
    # deliberately cannot express one.
    assert {field for field in sync.Storage.__dataclass_fields__} == {"exists", "upload"}
    source = Path(sync.__file__).read_text(encoding="utf-8")
    assert ".delete_object" not in source
    assert "delete_bucket" not in source


def test_committed_webp_headers_agree_with_the_manifest() -> None:
    """The stdlib WebP parser must read the same dimensions Pillow wrote."""
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    webps = [entry for entry in manifest["assets"] if entry["media"]["format"] == "webp"]
    assert len(webps) == 33
    for entry in webps:
        path = MANIFEST_PATH.parent / entry["media"]["path"]
        assert sync._raster_size(path, "webp") == (
            entry["media"]["width"],
            entry["media"]["height"],
        ), entry["id"]


def test_s3_adapter_is_importable_and_wired_to_the_real_helpers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    storage = s3_module
    adapter = sync.s3_storage()
    assert adapter.exists is storage.object_exists

    captured: dict[str, str] = {}

    def fake_upload(local_path: str, key: str, content_type: str) -> None:
        captured.update(local_path=local_path, key=key, content_type=content_type)

    monkeypatch.setattr(s3_module, "upload_from_path", fake_upload)
    adapter = sync.s3_storage()
    adapter.upload("local.webp", "library/x/a.webp", "image/webp")
    assert captured == {
        "local_path": "local.webp",
        "key": "library/x/a.webp",
        "content_type": "image/webp",
    }
