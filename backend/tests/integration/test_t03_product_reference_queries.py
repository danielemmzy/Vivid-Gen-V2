from __future__ import annotations

from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.asset import Asset
from app.models.product import Product
from app.models.project import Project
from app.orchestration.plan_validator import _load_owned_product_references
from tests.integration.conftest import new_id
from tests.query_counter import capture_queries

pytestmark = pytest.mark.integration


def _user() -> str:
    return f"user_t03_{uuid4().hex[:20]}"


async def _seed_project(session: AsyncSession, user_id: str) -> Project:
    project = Project(id=new_id("proj"), user_id=user_id, title="T03", status="ready")
    session.add(project)
    await session.flush()
    return project


async def _seed_products(
    session: AsyncSession, *, user_id: str, project: Project, count: int
) -> tuple[list[Product], list[Asset]]:
    products: list[Product] = []
    assets: list[Asset] = []
    for index in range(count):
        asset = Asset(
            id=new_id("asset"),
            project_id=project.id,
            user_id=user_id,
            type="image",
            source="upload",
            s3_key=f"uploads/{user_id}/{uuid4().hex}.png",
        )
        product = Product(
            id=new_id("product"),
            project_id=project.id,
            user_id=user_id,
            name=f"Product {index}",
            reference_asset_ids=[asset.id],
        )
        assets.append(asset)
        products.append(product)
    session.add_all([*assets, *products])
    await session.flush()
    return products, assets


@pytest.mark.asyncio
async def test_product_reference_reads_are_batched_and_owner_scoped(db_session, as_user):
    small_user, large_user = _user(), _user()
    await as_user(db_session, small_user)
    small_project = await _seed_project(db_session, small_user)
    small_products, small_assets = await _seed_products(
        db_session, user_id=small_user, project=small_project, count=1
    )

    await as_user(db_session, large_user)
    large_project = await _seed_project(db_session, large_user)
    large_products, large_assets = await _seed_products(
        db_session, user_id=large_user, project=large_project, count=12
    )
    await db_session.execute(text("SELECT set_config('app.is_system_context', 'true', false)"))
    foreign_asset = Asset(
        id=new_id("asset"),
        project_id=large_project.id,
        user_id=_user(),
        type="image",
        source="upload",
        s3_key=f"uploads/foreign/{uuid4().hex}.png",
    )
    db_session.add(foreign_asset)
    await db_session.flush()

    await as_user(db_session, small_user)
    with capture_queries(db_session) as small_log:
        small_product_map, small_asset_map = await _load_owned_product_references(
            db_session,
            user_id=small_user,
            project_id=small_project.id,
            product_ids={small_products[0].id},
        )
    await as_user(db_session, large_user)
    with capture_queries(db_session) as large_log:
        large_product_map, large_asset_map = await _load_owned_product_references(
            db_session,
            user_id=large_user,
            project_id=large_project.id,
            product_ids={*(product.id for product in large_products), "deleted-product"},
        )

    assert small_log.total == large_log.total == 2
    assert set(small_product_map) == {small_products[0].id}
    assert set(small_asset_map) == {small_assets[0].id}
    assert set(large_product_map) == {product.id for product in large_products}
    assert set(large_asset_map) == {asset.id for asset in large_assets}
    assert foreign_asset.id not in large_asset_map
