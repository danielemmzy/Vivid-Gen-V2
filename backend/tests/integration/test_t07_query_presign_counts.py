"""T07-B: query and presign counts at representative asset sizes.

T07-B's acceptance criterion is qualitative -- "query and presign counts are
measured across representative asset/timeline sizes" -- with no numeric
threshold. These tests make the two costs measurable and deterministic:

* SQL statements are counted with `tests.query_counter.capture_queries`, the
  same helper the T01/T02/T03 audit uses. The bounded-growth criterion is
  "the statement count does not change with N", not "zero statements".
* Presign calls are counted at the signing boundary itself
  (`s3._presign_uncached`), so the real T07-A cache stays in the request path.
  The signature function is replaced by a counter; no boto3/CloudFront work
  happens and no storage or provider call is made.
* A repeat poll inside one 30 s signing bucket must add zero signatures, and a
  poll after the bucket rolls must sign again. Both are asserted, so the tests
  document the cache's actual reuse window instead of assuming "always zero".

N is measured at 1, 5 and 25 items. Fixture inserts are flushed before the
capture starts, so setup statements are not attributed to the request.

Scope note: `backend/app/routers/projects.py` is modified in the working tree,
and `app/routers/assets_library.py`, `app/services/editor/snapshot.py` and
`app/services/asset_library/catalog.py` are untracked. These measurements
therefore describe the working-tree implementation, not a committed one.

`GET /assets/library` serves the packaged manifest, whose size is fixed at
build time, so it has no client-controlled N. It is measured once at its real
size and that limitation is recorded rather than faking a manifest.
"""
from __future__ import annotations

from types import SimpleNamespace
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import settings as app_settings
from app.models.asset import Asset
from app.models.generation import Generation
from app.models.project import Project, Shot
from app.routers.assets_library import get_asset_library
from app.routers.projects import get_project, list_project_assets
from app.services.storage import s3
from tests.query_counter import capture_queries

from .conftest import new_id

pytestmark = pytest.mark.integration

SIZES = (1, 5, 25)
TTL = app_settings.s3_presigned_ttl_seconds


def _user() -> str:
    return f"user_t07_{uuid4().hex[:20]}"


@pytest_asyncio.fixture(scope="module")
async def db_engine():
    engine = create_async_engine(
        app_settings.database_url,
        poolclass=NullPool,
        connect_args={
            "server_settings": {"app.is_system_context": "true", "app.current_user_id": ""}
        },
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


@pytest_asyncio.fixture
async def model_id(db_session):
    value = (
        await db_session.execute(text("SELECT id FROM core.ai_model LIMIT 1"))
    ).scalar_one_or_none()
    if value is None:
        pytest.skip("No AI model row is seeded in this database")
    return value


@pytest.fixture(autouse=True)
def presign_spy(monkeypatch):
    """Count signatures produced, keeping the T07-A cache in the real path."""
    s3._presign_cached.cache_clear()
    state = {"now": 10_000.0}
    calls: list[tuple[str, int]] = []

    def fake_sign(key: str, expires: int) -> str:
        calls.append((key, expires))
        return f"https://signed.example/{key}?n={len(calls)}"

    monkeypatch.setattr(s3, "time", lambda: state["now"])
    monkeypatch.setattr(s3, "_presign_uncached", fake_sign)
    try:
        yield SimpleNamespace(calls=calls, state=state, bucket=s3._PRESIGN_BUCKET_SECONDS)
    finally:
        s3._presign_cached.cache_clear()


async def _seed_storyboard(
    session: AsyncSession,
    *,
    user_id: str,
    model_id: str,
    shots: int,
) -> Project:
    project = Project(
        id=new_id("proj"),
        user_id=user_id,
        title=f"T07 {shots} shots",
        status="ready",
        output_s3_key=f"generations/{user_id}/{uuid4().hex}.mp4",
    )
    session.add(project)
    await session.flush()
    for index in range(shots):
        generation = Generation(
            id=new_id("gen"),
            user_id=user_id,
            type="text_to_video",
            status="completed",
            model_id=model_id,
            estimated_provider_cost_usd=0,
            output_s3_key=f"generations/{user_id}/{uuid4().hex}.mp4",
            thumbnail_s3_key=f"generations/{user_id}/{uuid4().hex}.jpg",
            duration_seconds=5,
        )
        session.add(generation)
        await session.flush()
        session.add(
            Shot(
                id=new_id("shot"),
                project_id=project.id,
                order_index=index,
                status="completed",
                prompt=f"Shot {index}",
                generation_id=generation.id,
                character_ids=[],
                generation_history=[],
            )
        )
    await session.flush()
    return project


def _table(rows: list[list[object]]) -> str:
    header = ["N", "statements", "presign calls", "sign(2nd poll)", "verdict"]
    widths = [
        max(len(str(row[index])) for row in [header, *rows]) for index in range(len(header))
    ]
    lines = [
        " | ".join(str(cell).ljust(widths[index]) for index, cell in enumerate(header)),
        "-+-".join("-" * width for width in widths),
    ]
    lines.extend(
        " | ".join(str(cell).ljust(widths[index]) for index, cell in enumerate(row))
        for row in rows
    )
    return "\n".join(lines)


@pytest.mark.asyncio
async def test_project_detail_counts_are_bounded(db_session, model_id, presign_spy):
    rows: list[list[object]] = []
    statement_counts: set[int] = set()

    for size in SIZES:
        user_id = _user()
        project = await _seed_storyboard(
            db_session, user_id=user_id, model_id=model_id, shots=size
        )
        s3._presign_cached.cache_clear()
        presign_spy.calls.clear()

        with capture_queries(db_session) as log:
            payload = await get_project(project.id, user_id=user_id, session=db_session)
        first_signs = len(presign_spy.calls)

        presign_spy.calls.clear()
        with capture_queries(db_session) as repeat_log:
            repeat = await get_project(project.id, user_id=user_id, session=db_session)
        repeat_signs = len(presign_spy.calls)

        shots = payload["shots"]
        assert len(shots) == size
        assert len(repeat["shots"]) == size
        assert all(shot["preview_url"] for shot in shots)
        assert all(shot["thumbnail_url"] for shot in shots)

        # One project output URL + one output and thumbnail per shot.
        assert first_signs == 1 + 2 * size
        # The same keys inside the same bucket must come from the cache.
        assert repeat_signs == 0
        assert repeat_log.total == log.total
        assert payload["output_url"] and repeat["output_url"] == payload["output_url"]

        statement_counts.add(log.total)
        rows.append([size, log.total, first_signs, repeat_signs, "pass" if repeat_signs == 0 else "fail"])

    assert len(statement_counts) == 1, (
        "project detail statements grew with shot count: " + repr(statement_counts)
    )
    print("\nproject detail (GET /projects/{id})\n" + _table(rows))


@pytest.mark.asyncio
async def test_project_detail_resigns_after_the_cache_bucket_rolls(
    db_session, model_id, presign_spy
):
    size = 25
    user_id = _user()
    project = await _seed_storyboard(
        db_session, user_id=user_id, model_id=model_id, shots=size
    )

    presign_spy.calls.clear()
    await get_project(project.id, user_id=user_id, session=db_session)
    cold = len(presign_spy.calls)

    presign_spy.calls.clear()
    await get_project(project.id, user_id=user_id, session=db_session)
    warm = len(presign_spy.calls)

    # Roll into the next 30 s bucket without changing keys or TTL.
    presign_spy.state["now"] += presign_spy.bucket + 1
    presign_spy.calls.clear()
    await get_project(project.id, user_id=user_id, session=db_session)
    rolled = len(presign_spy.calls)

    assert cold == 1 + 2 * size
    assert warm == 0, "a repeat poll inside one bucket must reuse every signature"
    assert rolled == cold, "after the bucket rolls the same keys are signed again"


@pytest.mark.asyncio
async def test_project_asset_library_counts_are_bounded(db_session, presign_spy):
    rows: list[list[object]] = []
    statement_counts: set[int] = set()

    for size in SIZES:
        user_id = _user()
        foreign_user = _user()
        project = Project(
            id=new_id("proj"), user_id=user_id, title=f"T07 assets {size}", status="ready"
        )
        db_session.add(project)
        await db_session.flush()

        own_keys: list[str] = []
        for index in range(size):
            key = f"uploads/{user_id}/{uuid4().hex}.mp3"
            own_keys.append(key)
            db_session.add(
                Asset(
                    id=new_id("asset"),
                    project_id=project.id,
                    user_id=user_id,
                    type="audio",
                    source="upload",
                    s3_key=key,
                    mime_type="audio/mpeg",
                    asset_metadata={"file_name": f"bed-{index}.mp3"},
                )
            )
        # Same project, different owner: must never appear or be signed.
        foreign_key = f"uploads/{foreign_user}/{uuid4().hex}.mp3"
        db_session.add(
            Asset(
                id=new_id("asset"),
                project_id=project.id,
                user_id=foreign_user,
                type="audio",
                source="upload",
                s3_key=foreign_key,
            )
        )
        # Another project owned by the caller: project scoping, also not signed.
        other_project = Project(
            id=new_id("proj"), user_id=user_id, title="other", status="ready"
        )
        db_session.add(other_project)
        await db_session.flush()
        other_key = f"uploads/{user_id}/{uuid4().hex}.mp3"
        db_session.add(
            Asset(
                id=new_id("asset"),
                project_id=other_project.id,
                user_id=user_id,
                type="audio",
                source="upload",
                s3_key=other_key,
            )
        )
        await db_session.flush()

        s3._presign_cached.cache_clear()
        presign_spy.calls.clear()
        with capture_queries(db_session) as log:
            payload = await list_project_assets(
                project.id, user_id=user_id, session=db_session
            )
        signed_keys = [key for key, _expires in presign_spy.calls]
        first_signs = len(signed_keys)

        presign_spy.calls.clear()
        with capture_queries(db_session) as repeat_log:
            repeat = await list_project_assets(
                project.id, user_id=user_id, session=db_session
            )
        repeat_signs = len(presign_spy.calls)

        assets = payload["assets"]
        assert len(assets) == size
        assert payload["kind"] == "audio"
        assert sorted(signed_keys) == sorted(own_keys)
        assert foreign_key not in signed_keys and other_key not in signed_keys
        assert all(asset["preview_url"] for asset in assets)
        assert len(repeat["assets"]) == size
        assert first_signs == size, "only the caller's assets in this project are signed"
        assert repeat_signs == 0
        assert repeat_log.total == log.total

        statement_counts.add(log.total)
        rows.append([size, log.total, first_signs, repeat_signs, "pass" if repeat_signs == 0 else "fail"])

    assert len(statement_counts) == 1, (
        "project asset list statements grew with asset count: " + repr(statement_counts)
    )
    assert statement_counts == {2}, (
        "expected one ownership read plus one asset read, got " + repr(statement_counts)
    )
    print("\nproject asset library (GET /projects/{id}/assets)\n" + _table(rows))


@pytest.mark.asyncio
async def test_curated_asset_library_is_fixed_size_and_reuses_signatures(
    db_session, presign_spy
):
    """The packaged manifest has no client-controlled N; measure its real size."""
    user_id = _user()
    s3._presign_cached.cache_clear()
    presign_spy.calls.clear()

    with capture_queries(db_session) as log:
        payload = await get_asset_library(
            category=None, q=None, tier=None, user_id=user_id, session=db_session
        )
    first_signs = len(presign_spy.calls)
    signed_keys = [key for key, _expires in presign_spy.calls]

    presign_spy.calls.clear()
    with capture_queries(db_session) as repeat_log:
        repeat = await get_asset_library(
            category=None, q=None, tier=None, user_id=user_id, session=db_session
        )
    repeat_signs = len(presign_spy.calls)

    url_count = sum(
        1
        for asset in payload["assets"]
        for field in ("media_url", "thumbnail_url")
        if asset.get(field)
    )
    distinct_urls = {
        asset[field]
        for asset in payload["assets"]
        for field in ("media_url", "thumbnail_url")
        if asset.get(field)
    }

    assert payload["count"] == len(payload["assets"])
    assert repeat["count"] == payload["count"]
    # Image/3D thumbnails deliberately reuse the media key, so a request can
    # hand the client more URLs than it signs. One signature per distinct key.
    assert first_signs == len(distinct_urls)
    assert first_signs == len(set(signed_keys))
    assert first_signs <= url_count
    assert repeat_signs == 0
    assert repeat_log.total == log.total
    # Raw keys must never cross the API boundary.
    assert all("media_key" not in asset and "thumbnail_key" not in asset for asset in payload["assets"])
    # The only SQL is the entitlement lookup; the catalog itself is a file.
    assert log.total == 1

    print(
        f"\ncurated asset library (GET /assets/library): fixed N={payload['count']} "
        f"from the packaged manifest, statements={log.total}, "
        f"signatures={first_signs}, repeat-poll signatures={repeat_signs}"
    )
    print(
        "limitation: N is build-time manifest size, so this endpoint cannot be "
        "measured at N=1/5/25 without replacing shipped catalog data"
    )
