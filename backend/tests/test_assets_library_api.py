"""`GET /assets/library` contract (plan Phase 5).

Covers the parts a browser test cannot: entitlement gating happens before any
media key exists, unknown filters are rejected rather than silently ignored,
and the response never carries a raw object key.
"""
from __future__ import annotations

import hashlib
import hmac
import time

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import settings
from app.main import app
from app.services.asset_library.schema import Manifest


def _headers(user_id: str = "user_library") -> dict[str, str]:
    ts = str(int(time.time()))
    signature = hmac.new(
        settings.internal_api_secret.encode(), f"{user_id}:{ts}:user".encode(), hashlib.sha256
    ).hexdigest()
    return {
        "X-Vivid-User-ID": user_id,
        "X-Vivid-Timestamp": ts,
        "X-Vivid-Role": "user",
        "X-Vivid-Signature": signature,
    }


def _asset(asset_id: str, **overrides) -> dict:
    payload = {
        "id": asset_id,
        "category": "badges_cta",
        "title": f"Badge {asset_id}",
        "tags": ["badge"],
        "tier": "free",
        "render_kind": "raster_overlay",
        "capabilities": ["raster_overlay"],
        "media": {
            "path": f"raster/{asset_id}.webp",
            "format": "webp",
            "width": 512,
            "height": 512,
            "sha256": "b" * 64,
        },
        "license": {"kind": "original", "commercial_use": True, "attribution": "Vivid Gen"},
        "defaults": {"position": "bottom_right", "size": "md", "opacity": 1.0},
        "featured_in_editor": True,
        "deprecated": False,
    }
    payload.update(overrides)
    return payload


@pytest.fixture()
def library(monkeypatch):
    """Serve a fixed manifest with presigning replaced by a visible stand-in."""
    catalog = Manifest(
        version="2026.11.9",
        assets=[
            _asset("lib_badge_free"),
            _asset("lib_badge_premium", tier="premium", title="Premium badge"),
            _asset("lib_badge_old", deprecated=True, featured_in_editor=False, title="Old badge"),
            _asset("lib_sticker_star", category="icons_stickers", title="Star sticker"),
        ],
    )
    monkeypatch.setattr("app.routers.assets_library.load_manifest", lambda: catalog)
    monkeypatch.setattr(
        "app.routers.assets_library.presign_download",
        lambda key, expires=900: f"https://signed.example/{key}",
    )
    return catalog


async def _get(url: str, user_id: str = "user_library") -> object:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.get(url, headers=_headers(user_id))


@pytest.mark.asyncio
async def test_catalog_is_entitlement_aware_and_hides_deprecated(library, monkeypatch):
    async def no_entitlement(_session, _user_id):
        return None

    monkeypatch.setattr("app.routers.assets_library.get_user_entitlement", no_entitlement)
    from app.dependencies import db_session

    app.dependency_overrides[db_session] = lambda: None
    try:
        response = await _get("/api/v1/assets/library")
    finally:
        app.dependency_overrides.pop(db_session, None)

    assert response.status_code == 200, response.text
    body = response.json()
    ids = {asset["id"] for asset in body["assets"]}
    assert ids == {"lib_badge_free", "lib_badge_premium", "lib_sticker_star"}
    assert body["entitlement"]["premium_assets"] is False
    assert body["catalog_version"] == "2026.11.9"

    free = next(a for a in body["assets"] if a["id"] == "lib_badge_free")
    premium = next(a for a in body["assets"] if a["id"] == "lib_badge_premium")
    assert free["media_url"].startswith("https://signed.example/library/")
    assert premium["locked"] is True
    # A locked asset carries no key and no URL at all.
    assert "media_url" not in premium
    assert "thumbnail_url" not in premium
    assert all("media_key" not in asset for asset in body["assets"])


@pytest.mark.asyncio
async def test_subscription_feature_alone_does_not_unlock_unquoted_premium_media(library, monkeypatch):
    async def premium(_session, _user_id):
        return {"features": ["premium_assets"]}

    monkeypatch.setattr("app.routers.assets_library.get_user_entitlement", premium)
    from app.dependencies import db_session

    app.dependency_overrides[db_session] = lambda: None
    try:
        response = await _get("/api/v1/assets/library")
    finally:
        app.dependency_overrides.pop(db_session, None)

    body = response.json()
    premium_asset = next(a for a in body["assets"] if a["id"] == "lib_badge_premium")
    assert premium_asset["locked"] is True
    assert "media_url" not in premium_asset
    assert body["entitlement"]["premium_assets"] is False


@pytest.mark.asyncio
async def test_filters_and_invalid_filter_handling(library, monkeypatch):
    async def no_entitlement(_session, _user_id):
        return None

    monkeypatch.setattr("app.routers.assets_library.get_user_entitlement", no_entitlement)
    from app.dependencies import db_session

    app.dependency_overrides[db_session] = lambda: None
    try:
        stickers = (await _get("/api/v1/assets/library?category=icons_stickers")).json()
        search = (await _get("/api/v1/assets/library?q=premium")).json()
        bad = await _get("/api/v1/assets/library?category=not_a_category")
    finally:
        app.dependency_overrides.pop(db_session, None)

    assert [a["id"] for a in stickers["assets"]] == ["lib_sticker_star"]
    assert [a["id"] for a in search["assets"]] == ["lib_badge_premium"]
    assert bad.status_code == 422
    assert bad.json()["error"]["code"] == "INVALID_ASSET_QUERY"


@pytest.mark.asyncio
async def test_empty_manifest_is_a_valid_catalog(monkeypatch):
    async def no_entitlement(_session, _user_id):
        return None

    monkeypatch.setattr("app.routers.assets_library.get_user_entitlement", no_entitlement)
    monkeypatch.setattr("app.routers.assets_library.load_manifest", lambda: Manifest(version="2026.11.0", assets=[]))
    from app.dependencies import db_session

    app.dependency_overrides[db_session] = lambda: None
    try:
        response = await _get("/api/v1/assets/library")
    finally:
        app.dependency_overrides.pop(db_session, None)

    body = response.json()
    assert response.status_code == 200
    assert body["assets"] == []
    assert body["count"] == 0
    assert len(body["categories"]) > 0
