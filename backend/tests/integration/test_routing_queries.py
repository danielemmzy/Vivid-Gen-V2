"""Model routing must read provider health once per candidate pool.

`select_model` used to call `provider_health.get_status` and then
`get_health` for every candidate, and it scores each tier twice (normal and
degraded pass). On an 8-scene production that repeated the same
`provider_health` SELECT dozens of times inside the synchronous
`POST /projects/{id}/approve-plan` request. The tests pin two things:
one query for the whole pool regardless of size, and identical routing
decisions now that the row is fetched up front.
"""
from __future__ import annotations

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import settings as app_settings
from app.core.constants import ProviderAvailabilityStatus
from app.models.provider_health import ProviderHealth
from app.orchestration import model_router
from app.orchestration.model_router import RoutingRequest, select_model
from tests.query_counter import capture_queries

pytestmark = pytest.mark.integration


@pytest_asyncio.fixture(scope="module")
async def db_engine():
    """NullPool so connections never outlive the event loop that made them."""
    engine = create_async_engine(
        app_settings.database_url,
        poolclass=NullPool,
        connect_args={"server_settings": {"app.is_system_context": "true"}},
    )
    try:
        async with engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
    except Exception as exc:  # noqa: BLE001 - missing local DB is a skip, not a failure
        await engine.dispose()
        pytest.skip(f"PostgreSQL is not reachable: {exc}")
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def db_session(db_engine):
    async with db_engine.connect() as connection:
        outer = await connection.begin()
        session = AsyncSession(
            bind=connection,
            expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        )
        try:
            yield session
        finally:
            await session.close()
            if outer.is_active:
                await outer.rollback()


def _candidate(index: int, *, price: float = 10.0) -> dict:
    return {
        "id": f"model_route_probe_{index}",
        "name": f"Route probe {index}",
        "provider": "fake",
        "type": "text_to_video",
        "price": price,
        "quality_tier": "standard",
        "enabled": True,
    }


def _use_pool(monkeypatch, models: list[dict]) -> None:
    monkeypatch.setattr(
        model_router,
        "candidates_for",
        lambda capability, require_movie_shot_support=False: list(models),
    )


@pytest.mark.asyncio
async def test_health_lookup_is_one_query_for_the_whole_pool(db_session, monkeypatch):
    small = [_candidate(index) for index in range(5)]
    large = [_candidate(index) for index in range(25)]
    db_session.add_all(
        [
            ProviderHealth(
                id=f"phealth_route_probe_{index}",
                provider="fake",
                model_id=f"model_route_probe_{index}",
                capability="text_to_video",
                status=ProviderAvailabilityStatus.AVAILABLE,
            )
            for index in range(25)
        ]
    )
    await db_session.flush()

    _use_pool(monkeypatch, small)
    with capture_queries(db_session) as small_log:
        chosen_small = await select_model(db_session, RoutingRequest(capability="text_to_video"))

    _use_pool(monkeypatch, large)
    with capture_queries(db_session) as large_log:
        chosen_large = await select_model(db_session, RoutingRequest(capability="text_to_video"))

    assert chosen_small["id"] in {model["id"] for model in small}
    assert chosen_large["id"] in {model["id"] for model in large}
    assert small_log.total == large_log.total, (
        f"routing statements grew with candidate count:\n"
        f"5 candidates:\n{small_log.summary()}\n25 candidates:\n{large_log.summary()}"
    )
    assert len(large_log.statements_matching("provider_health")) == 1


@pytest.mark.asyncio
async def test_failed_candidate_is_skipped_when_a_healthy_one_exists(db_session, monkeypatch):
    healthy = _candidate(0)
    failed = _candidate(1)
    db_session.add_all(
        [
            ProviderHealth(
                id="phealth_route_healthy",
                provider="fake",
                model_id=healthy["id"],
                capability="text_to_video",
                status=ProviderAvailabilityStatus.AVAILABLE,
            ),
            ProviderHealth(
                id="phealth_route_failed",
                provider="fake",
                model_id=failed["id"],
                capability="text_to_video",
                status=ProviderAvailabilityStatus.FAILED,
            ),
        ]
    )
    await db_session.flush()
    _use_pool(monkeypatch, [failed, healthy])

    chosen = await select_model(db_session, RoutingRequest(capability="text_to_video"))

    assert chosen["id"] == healthy["id"]


@pytest.mark.asyncio
async def test_degraded_pass_still_uses_every_candidate_failed(db_session, monkeypatch):
    """The documented last-resort behavior: a FAILED provider is better than
    no generation at all when nothing else is left."""
    first, second = _candidate(0), _candidate(1)
    db_session.add_all(
        [
            ProviderHealth(
                id=f"phealth_route_failed_{index}",
                provider="fake",
                model_id=model["id"],
                capability="text_to_video",
                status=ProviderAvailabilityStatus.FAILED,
            )
            for index, model in enumerate((first, second))
        ]
    )
    await db_session.flush()
    _use_pool(monkeypatch, [first, second])

    chosen = await select_model(db_session, RoutingRequest(capability="text_to_video"))

    assert chosen["id"] in {first["id"], second["id"]}


@pytest.mark.asyncio
async def test_prefetched_latency_still_breaks_a_tie(db_session, monkeypatch):
    fast, unknown = _candidate(0), _candidate(1)
    db_session.add_all(
        [
            ProviderHealth(
                id="phealth_route_fast",
                provider="fake",
                model_id=fast["id"],
                capability="text_to_video",
                status=ProviderAvailabilityStatus.AVAILABLE,
                avg_latency_ms=100,
            ),
            ProviderHealth(
                id="phealth_route_unknown",
                provider="fake",
                model_id=unknown["id"],
                capability="text_to_video",
                status=ProviderAvailabilityStatus.AVAILABLE,
            ),
        ]
    )
    await db_session.flush()
    _use_pool(monkeypatch, [unknown, fast])

    chosen = await select_model(db_session, RoutingRequest(capability="text_to_video"))

    assert chosen["id"] == fast["id"]
