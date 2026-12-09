"""Asset-library catalog access and entitlement rules.

Reads the packaged manifest, resolves immutable S3 keys, filters/searches the
catalog, and enforces premium gating. No S3 client here: the router presigns
the keys this module returns, and the renderer downloads them. Keeping the
policy pure makes catalog/save/render gating identical and testable.
"""
from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from app.core.exceptions import AssetEntitlementRequired, AssetNotFoundError
from app.services.asset_library.schema import (
    CATEGORIES,
    THREE_D_LABEL,
    AssetEntry,
    Manifest,
)

MANIFEST_PATH = Path(__file__).resolve().parents[2] / "assets" / "library" / "manifest.json"
LIBRARY_PREFIX = "library"
BRANDKIT_SLOTS = frozenset({"logo", "watermark", "music"})
PREMIUM_ASSET_FEATURE = "premium_assets"

AssetReferenceKind = Literal["catalog", "brandkit", "project"]


@lru_cache(maxsize=1)
def _default_manifest() -> Manifest:
    """Packaged catalog, parsed and validated once per process.

    `manifest.json` is 36 KB and validating it through pydantic measured
    6.7 ms median (20 ms p95) on this machine. It used to be re-read on every
    `GET /projects/{id}` (via `asset_catalog_version`) and on every editor
    timeline save, so caching removes that from the hot path. The file is
    packaged, immutable data — there is no runtime writer — and every call
    site treats the returned model as read-only.
    """
    return Manifest.model_validate(json.loads(MANIFEST_PATH.read_text(encoding="utf-8")))


def load_manifest(path: str | Path | None = None) -> Manifest:
    if path is None:
        return _default_manifest()
    target = Path(path)
    return Manifest.model_validate(json.loads(target.read_text(encoding="utf-8")))


def library_key(asset: AssetEntry) -> str:
    """Immutable content-addressed key; the same asset never changes location."""
    sha12 = asset.media.sha256[:12]
    return f"{LIBRARY_PREFIX}/{asset.id}/{sha12}.{asset.media.format}"


def thumbnail_key(asset: AssetEntry) -> str | None:
    return library_key(asset) if asset.render_kind != "audio" else None


def display_label(asset: AssetEntry) -> str | None:
    return THREE_D_LABEL if asset.category == "three_d" else None


def premium_assets_allowed(_entitlement: Mapping[str, Any] | None) -> bool:
    # A subscription feature alone is not an approved credit purchase. Until
    # the quote/unlock ledger exists, keep premium media locked for every plan.
    return False


def public_asset(
    asset: AssetEntry,
    *,
    premium_assets: bool,
) -> dict[str, Any]:
    """Catalog payload for one asset.

    Locked assets expose no media key at all, so the frontend cannot render a
    direct URL even if it ignores `locked`.
    """
    locked = asset.tier == "premium" and not premium_assets
    payload: dict[str, Any] = {
        "id": asset.id,
        "category": asset.category,
        "title": asset.title,
        "label": display_label(asset),
        "tags": list(asset.tags),
        "tier": asset.tier,
        "render_kind": asset.render_kind,
        "capabilities": list(asset.capabilities),
        "featured_in_editor": asset.featured_in_editor,
        "deprecated": asset.deprecated,
        "license": {
            "kind": asset.license.kind,
            "commercial_use": asset.license.commercial_use,
            "attribution": asset.license.attribution,
            "url": asset.license.url,
        },
        "defaults": asset.defaults.model_dump(),
        "text_slot": asset.text_slot.model_dump() if asset.text_slot else None,
        "media": {
            "format": asset.media.format,
            "mime_type": asset.mime_type,
            "width": asset.media.width,
            "height": asset.media.height,
            "duration_seconds": asset.media.duration_seconds,
        },
        "locked": locked,
        "lock_reason": "premium" if locked else None,
    }
    if not locked:
        payload["media_key"] = library_key(asset)
        payload["thumbnail_key"] = thumbnail_key(asset)
    return payload


def filter_assets(
    manifest: Manifest,
    *,
    category: str | None = None,
    query: str | None = None,
    tier: str | None = None,
    include_deprecated: bool = False,
) -> list[AssetEntry]:
    if category is not None and category not in CATEGORIES:
        raise ValueError(f"unknown asset category: {category}")
    if tier is not None and tier not in ("free", "premium"):
        raise ValueError(f"unknown asset tier: {tier}")
    needle = (query or "").strip().lower()
    assets: list[AssetEntry] = []
    for asset in manifest.assets:
        if asset.deprecated and not include_deprecated:
            continue
        if category is not None and asset.category != category:
            continue
        if tier is not None and asset.tier != tier:
            continue
        if needle:
            haystack = " ".join([asset.title, asset.category, *asset.tags]).lower()
            if needle not in haystack:
                continue
        assets.append(asset)
    return assets


def catalog_payload(
    manifest: Manifest,
    *,
    premium_assets: bool,
    category: str | None = None,
    query: str | None = None,
    tier: str | None = None,
) -> dict[str, Any]:
    """Full `GET /assets/library` body, minus presigned URLs (router adds them)."""
    assets = filter_assets(manifest, category=category, query=query, tier=tier)
    counts = {key: 0 for key in CATEGORIES}
    for asset in filter_assets(manifest, query=query, tier=tier):
        counts[asset.category] = counts.get(asset.category, 0) + 1
    return {
        "catalog_version": manifest.version,
        "assets": [public_asset(asset, premium_assets=premium_assets) for asset in assets],
        "categories": [
            {"key": key, "count": counts.get(key, 0)} for key in CATEGORIES
        ],
        "count": len(assets),
        "entitlement": {
            "premium_assets": premium_assets,
            "required_feature": PREMIUM_ASSET_FEATURE,
        },
    }


def require_asset(
    manifest: Manifest,
    asset_id: str,
    *,
    premium_assets: bool,
    allow_deprecated: bool = False,
) -> AssetEntry:
    """Resolve a catalog id for save/render, enforcing tier and availability.

    Render paths pass `allow_deprecated=True`: an asset referenced before it was
    deprecated must still render, and library objects are never deleted.
    """
    asset = manifest.by_id(asset_id)
    if asset is None:
        raise AssetNotFoundError(
            "Asset not found in the library",
            details={"asset_id": asset_id},
        )
    if asset.deprecated and not allow_deprecated:
        raise AssetNotFoundError(
            "This asset is no longer available to add to new timelines",
            details={"asset_id": asset_id, "deprecated": True},
        )
    if asset.tier == "premium" and not premium_assets:
        raise AssetEntitlementRequired(
            "This premium asset needs a separate credit quote and your approval. That purchase is not available yet.",
            details={"asset_id": asset_id, "tier": asset.tier, "quote_required": True},
        )
    return asset


@dataclass(frozen=True)
class AssetReference:
    kind: AssetReferenceKind
    asset_id: str
    brandkit_id: str | None = None
    slot: str | None = None


def parse_asset_reference(value: str) -> AssetReference:
    """Classify a timeline `assetId` without touching the database.

    - `lib_*` / `library:*` -> curated catalog asset
    - `brandkit:{kitId}:{logo|watermark|music}` -> caller-owned brand kit
    - anything else -> project asset id (validated against ownership later)
    """
    if not isinstance(value, str) or not value.strip():
        raise AssetNotFoundError("Asset reference must be a non-empty string")
    if value.startswith("library:"):
        return AssetReference(kind="catalog", asset_id=value.split(":", 1)[1])
    if value.startswith("lib_"):
        return AssetReference(kind="catalog", asset_id=value)
    if value.startswith("brandkit:"):
        parts = value.split(":")
        if len(parts) != 3 or not parts[1] or parts[2] not in BRANDKIT_SLOTS:
            raise AssetNotFoundError(
                "Malformed brand-kit asset reference",
                details={"asset_id": value, "expected": "brandkit:{kitId}:{logo|watermark|music}"},
            )
        return AssetReference(kind="brandkit", asset_id=value, brandkit_id=parts[1], slot=parts[2])
    return AssetReference(kind="project", asset_id=value)
