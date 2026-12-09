"""Built-in assets library catalog (plan Phase 5).

One read-only endpoint over the curated manifest
(`app/assets/library/manifest.json`). There is no database catalog: the
manifest is the source of truth and the media lives at immutable,
content-addressed S3 keys under `library/`.

Licensing and entitlement rules enforced here rather than in the UI:

- a premium asset without the premium-assets feature carries no media key at
  all, so a client that ignores `locked` still has nothing to fetch;
- deprecated entries stay resolvable for timelines that already reference them
  but are hidden from the catalog;
- media is returned as a short-lived presigned URL, never as a public object
  URL and never as the raw key.

An empty manifest is a valid state (Phase 0 shipped empty on purpose), so the
endpoint answers 200 with `count: 0` and the frontend renders its empty state.
"""
from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import InvalidAssetQuery
from app.dependencies import current_user_id, db_session
from app.services.asset_library.catalog import (
    catalog_payload,
    load_manifest,
    premium_assets_allowed,
)
from app.services.entitlements import get_user_entitlement
from app.services.storage.s3 import presign_download

router = APIRouter(prefix="/assets", tags=["assets"])


@router.get("/library")
async def get_asset_library(
    category: str | None = Query(default=None, max_length=40),
    q: str | None = Query(default=None, max_length=80),
    tier: str | None = Query(default=None, max_length=16),
    user_id: str = Depends(current_user_id),
    session: AsyncSession = Depends(db_session),
):
    """The curated catalog the editor can insert, filtered and entitlement-aware."""
    premium = premium_assets_allowed(await get_user_entitlement(session, user_id))
    try:
        payload = catalog_payload(
            load_manifest(),
            premium_assets=premium,
            category=category,
            query=q,
            tier=tier,
        )
    except ValueError as exc:
        raise InvalidAssetQuery(str(exc)) from exc

    for asset in payload["assets"]:
        media_key = asset.pop("media_key", None)
        thumbnail_key = asset.pop("thumbnail_key", None)
        if media_key:
            asset["media_url"] = presign_download(media_key)
            asset["media_expires_in"] = 900
        if thumbnail_key:
            asset["thumbnail_url"] = presign_download(thumbnail_key)
    return payload
