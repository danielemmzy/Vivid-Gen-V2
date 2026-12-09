"""Asset-library manifest integrity, catalog filtering, and entitlement gating."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.exceptions import AssetEntitlementRequired, AssetNotFoundError
from app.services.asset_library.catalog import (
    MANIFEST_PATH,
    _default_manifest,
    catalog_payload,
    display_label,
    library_key,
    load_manifest,
    parse_asset_reference,
    premium_assets_allowed,
    public_asset,
    require_asset,
)
from app.services.asset_library.schema import (
    THREE_D_LABEL,
    Manifest,
)

SHA = "a" * 64


def raster_asset(**overrides) -> dict:
    asset_id = overrides.get("id", "lib_badge_new_01")
    media = overrides.pop("media", None) or {
        "path": f"raster/{asset_id}.webp",
        "format": "webp",
        "width": 512,
        "height": 512,
        "sha256": SHA,
    }
    asset = {
        "id": asset_id,
        "category": "badges_cta",
        "title": "New badge",
        "tags": ["Badge", "new", "badge"],
        "tier": "free",
        "render_kind": "raster_overlay",
        "capabilities": ["raster_overlay"],
        "media": media,
        "license": {
            "kind": "original",
            "commercial_use": True,
            "attribution": "Vivid Gen",
            "url": None,
        },
        "defaults": {"position": "bottom_right", "size": "md", "opacity": 1.0},
        "featured_in_editor": True,
        "deprecated": False,
    }
    asset.update(overrides)
    return asset


def audio_asset(**overrides) -> dict:
    asset_id = overrides.get("id", "lib_sfx_whoosh_01")
    media = overrides.pop("media", None) or {
        "path": f"audio/{asset_id}.mp3",
        "format": "mp3",
        "duration_seconds": 0.8,
        "sha256": SHA,
    }
    asset = {
        "id": asset_id,
        "category": "music_sfx",
        "title": "Whoosh",
        "tags": ["sfx", "whoosh"],
        "tier": "free",
        "render_kind": "audio",
        "capabilities": ["audio"],
        "media": media,
        "license": {"kind": "original", "commercial_use": True, "attribution": "Vivid Gen"},
        "featured_in_editor": False,
        "deprecated": False,
    }
    asset.update(overrides)
    return asset


def manifest(*assets: dict) -> Manifest:
    return Manifest(version="2026.11.1", assets=list(assets))


def test_packaged_manifest_ships_the_38_asset_starter_pack() -> None:
    loaded = load_manifest()

    assert loaded.version == "2026.11.1"
    assert len(loaded.assets) == 38
    counts: dict[str, int] = {}
    for asset in loaded.assets:
        counts[asset.category] = counts.get(asset.category, 0) + 1
    assert counts == {
        "images_backgrounds": 6,
        "icons_stickers": 6,
        "badges_cta": 5,
        "frames_borders": 4,
        "titles_lower_thirds": 4,
        "three_d": 3,
        "overlays_effects": 5,
        "music_sfx": 5,
    }
    # Every entry is original work with a recorded creator, and every entry has
    # a file on disk: the manifest is not allowed to advertise missing media.
    root = Path(MANIFEST_PATH).parent
    for asset in loaded.assets:
        assert asset.license.kind == "original"
        assert asset.license.commercial_use is True
        assert asset.license.attribution
        assert (root / asset.media.path).is_file(), asset.media.path
    assert json.loads(Path(MANIFEST_PATH).read_text(encoding="utf-8"))["version"] == "2026.11.1"


def test_valid_raster_and_audio_assets_validate() -> None:
    loaded = manifest(raster_asset(), audio_asset())

    assert loaded.by_id("lib_badge_new_01").tags == ["badge", "new"]
    assert loaded.by_id("lib_sfx_whoosh_01").media.duration_seconds == 0.8


def test_library_key_is_content_addressed_and_immutable() -> None:
    asset = manifest(raster_asset()).assets[0]

    assert library_key(asset) == "library/lib_badge_new_01/aaaaaaaaaaaa.webp"
    assert library_key(asset) == library_key(asset)


def test_duplicate_ids_and_media_paths_are_rejected() -> None:
    with pytest.raises(ValidationError):
        manifest(raster_asset(), raster_asset())

    duplicate_path = audio_asset(
        id="lib_sfx_click_01",
        media={
            "path": "audio/lib_sfx_whoosh_01.mp3",
            "format": "mp3",
            "duration_seconds": 0.5,
            "sha256": SHA,
        },
    )
    with pytest.raises(ValidationError):
        manifest(audio_asset(), duplicate_path)


@pytest.mark.parametrize(
    "overrides",
    [
        {"id": "badge"},
        {"category": "not_a_category"},
        {"capabilities": ["teleport"]},
        {"render_kind": "raster_overlay", "capabilities": []},
        {
            "license": {"kind": "original", "commercial_use": False, "attribution": "Vivid Gen"}
        },
        {"license": {"kind": "cc_by", "commercial_use": True}},
        {
            "media": {
                "path": "raster/lib_badge_new_01.webp",
                "format": "webp",
                "sha256": SHA,
            }
        },
        {
            "media": {
                "path": "raster/lib_badge_new_01.webp",
                "format": "webp",
                "width": 512,
                "height": 512,
                "sha256": "not-a-hash",
            }
        },
        {"source_svg": "../escape.svg"},
        {"text_slot": {"position": "bottom_left", "size": "md", "max_chars": 20}},
    ],
)
def test_invalid_raster_entries_are_rejected(overrides) -> None:
    with pytest.raises(ValidationError):
        manifest(raster_asset(**overrides))


def test_audio_requires_duration_and_audio_format() -> None:
    broken = audio_asset(
        media={"path": "audio/lib_sfx_whoosh_01.mp3", "format": "mp3", "sha256": SHA}
    )
    with pytest.raises(ValidationError):
        manifest(broken)

    wrong_format = audio_asset(
        media={
            "path": "audio/lib_sfx_whoosh_01.mp3",
            "format": "webp",
            "duration_seconds": 1,
            "sha256": SHA,
        }
    )
    with pytest.raises(ValidationError):
        manifest(wrong_format)


def test_three_d_must_be_a_pre_rendered_raster() -> None:
    three_d = raster_asset(
        id="lib_coin_3d_01",
        category="three_d",
        title="Glossy coin",
        media={
            "path": "raster/lib_coin_3d_01.webp",
            "format": "webp",
            "width": 512,
            "height": 512,
            "sha256": SHA,
        },
    )
    loaded = manifest(three_d)
    assert display_label(loaded.assets[0]) == THREE_D_LABEL

    with pytest.raises(ValidationError):
        manifest(raster_asset(id="lib_coin_3d_01", category="three_d", render_kind="full_frame", capabilities=["full_frame_overlay"]))


def test_text_plate_requires_slot_and_slot_requires_capability() -> None:
    plate = raster_asset(
        id="lib_lower_third_01",
        category="titles_lower_thirds",
        capabilities=["raster_overlay", "text_plate"],
        text_slot={"position": "bottom_left", "size": "md", "max_chars": 48},
    )
    assert manifest(plate).assets[0].text_slot.max_chars == 48

    with pytest.raises(ValidationError):
        manifest(raster_asset(capabilities=["raster_overlay", "text_plate"]))


def test_premium_assets_are_locked_without_a_media_key() -> None:
    premium = raster_asset(id="lib_badge_pro_01", tier="premium")
    loaded = manifest(premium)
    asset = loaded.assets[0]

    locked = public_asset(asset, premium_assets=False)
    assert locked["locked"] is True
    assert locked["lock_reason"] == "premium"
    assert "media_key" not in locked
    assert "thumbnail_key" not in locked

    unlocked = public_asset(asset, premium_assets=True)
    assert unlocked["locked"] is False
    assert unlocked["media_key"].startswith("library/")


def test_free_asset_has_keys_and_audio_has_no_thumbnail() -> None:
    loaded = manifest(audio_asset())
    payload = public_asset(loaded.assets[0], premium_assets=False)

    assert payload["media_key"] == "library/lib_sfx_whoosh_01/aaaaaaaaaaaa.mp3"
    assert payload["thumbnail_key"] is None


def test_require_asset_enforces_tier_and_deprecation() -> None:
    loaded = manifest(
        raster_asset(),
        raster_asset(id="lib_badge_pro_01", tier="premium"),
        raster_asset(id="lib_badge_old_01", deprecated=True, featured_in_editor=False),
    )

    with pytest.raises(AssetEntitlementRequired):
        require_asset(loaded, "lib_badge_pro_01", premium_assets=False)
    assert require_asset(loaded, "lib_badge_pro_01", premium_assets=True).id == "lib_badge_pro_01"

    with pytest.raises(AssetNotFoundError) as error:
        require_asset(loaded, "lib_badge_old_01", premium_assets=True)
    assert error.value.details["deprecated"] is True
    # Existing timelines keep rendering deprecated assets.
    assert require_asset(
        loaded, "lib_badge_old_01", premium_assets=True, allow_deprecated=True
    ).id == "lib_badge_old_01"

    with pytest.raises(AssetNotFoundError):
        require_asset(loaded, "lib_missing", premium_assets=True)


def test_catalog_payload_filters_and_counts() -> None:
    loaded = manifest(
        raster_asset(),
        raster_asset(id="lib_badge_pro_01", tier="premium", title="Pro badge"),
        audio_asset(),
    )

    payload = catalog_payload(loaded, premium_assets=False)
    assert payload["count"] == 3
    counts = {item["key"]: item["count"] for item in payload["categories"]}
    assert counts["badges_cta"] == 2
    assert counts["music_sfx"] == 1

    filtered = catalog_payload(loaded, premium_assets=False, category="music_sfx")
    assert [item["id"] for item in filtered["assets"]] == ["lib_sfx_whoosh_01"]

    searched = catalog_payload(loaded, premium_assets=False, query="pro badge")
    assert [item["id"] for item in searched["assets"]] == ["lib_badge_pro_01"]

    premium_only = catalog_payload(loaded, premium_assets=True, tier="premium")
    assert premium_only["assets"][0]["locked"] is False


def test_catalog_rejects_unknown_filter_values() -> None:
    loaded = manifest(raster_asset())
    with pytest.raises(ValueError):
        catalog_payload(loaded, premium_assets=False, category="nope")
    with pytest.raises(ValueError):
        catalog_payload(loaded, premium_assets=False, tier="gold")


def test_premium_assets_stay_locked_until_the_credit_quote_flow_exists() -> None:
    assert premium_assets_allowed({"features": ["premium_assets"]}) is False
    assert premium_assets_allowed({"features": ["captions"]}) is False
    assert premium_assets_allowed(None) is False


@pytest.mark.parametrize(
    ("value", "kind", "asset_id", "brandkit_id", "slot"),
    [
        ("lib_badge_new_01", "catalog", "lib_badge_new_01", None, None),
        ("library:lib_sfx_whoosh_01", "catalog", "lib_sfx_whoosh_01", None, None),
        ("brandkit:kit_1:logo", "brandkit", "brandkit:kit_1:logo", "kit_1", "logo"),
        ("asset_uploaded", "project", "asset_uploaded", None, None),
    ],
)
def test_parse_asset_reference(value, kind, asset_id, brandkit_id, slot) -> None:
    reference = parse_asset_reference(value)

    assert reference.kind == kind
    assert reference.asset_id == asset_id
    assert reference.brandkit_id == brandkit_id
    assert reference.slot == slot


@pytest.mark.parametrize("value", ["", "brandkit:kit_1", "brandkit:kit_1:poster", "brandkit::logo"])
def test_malformed_brandkit_reference_is_not_found(value) -> None:
    if value == "":
        with pytest.raises(AssetNotFoundError):
            parse_asset_reference(value)
    else:
        with pytest.raises(AssetNotFoundError):
            parse_asset_reference(value)

def test_packaged_manifest_is_parsed_once_per_process() -> None:
    """The 36 KB catalog is immutable packaged data; re-parsing it per request
    measured 6.7 ms median (20 ms p95), so the default path is cached."""
    before = _default_manifest.cache_info()
    first = load_manifest()
    after_first = _default_manifest.cache_info()
    second = load_manifest()
    after_second = _default_manifest.cache_info()

    assert first is second
    assert first.version == "2026.11.1"
    # The second call must be a cache hit: no additional parse. Asserted on the
    # counters (not a wall-clock time) so it cannot flake on a busy machine.
    assert after_second.misses == after_first.misses
    assert after_second.hits == after_first.hits + 1
    assert after_first.misses - before.misses in (0, 1)

    # An explicit path still parses independently, so tests and tooling that
    # point at a different manifest keep working.
    other = load_manifest(MANIFEST_PATH)
    assert other is not first
    assert other.version == first.version
