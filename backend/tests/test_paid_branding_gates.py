"""Paid branding extras require a quoted purchase path that is not live yet."""

from types import SimpleNamespace

import pytest

from app.core.exceptions import BrandKitPricingUnavailable
from app.routers import brand_kits
from app.services.asset_library.catalog import premium_assets_allowed


class _ExistingKitSession:
    def __init__(self):
        self.calls = 0

    async def execute(self, *_args, **_kwargs):
        self.calls += 1
        return SimpleNamespace(scalar_one=lambda: 1)


@pytest.mark.asyncio
async def test_second_brand_kit_is_blocked_until_price_confirmation_exists(monkeypatch):
    async def creator_entitlement(_session, _user_id):
        return {"plan_key": "creator", "features": ["brand_kits"]}

    monkeypatch.setattr(brand_kits, "get_user_entitlement", creator_entitlement)
    session = _ExistingKitSession()

    with pytest.raises(BrandKitPricingUnavailable):
        await brand_kits.create_brand_kit(
            brand_kits.CreateBrandKitRequest(name="Second kit"), "user-1", session,
        )

    assert session.calls == 2


def test_premium_assets_stay_locked_even_for_a_plan_feature_until_user_unlock_exists():
    assert premium_assets_allowed({"features": ["premium_assets"]}) is False
