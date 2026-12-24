"""Concurrent scheduler checkpoint creation and contention.

`SELECT ... FOR UPDATE` cannot lock a row that does not exist yet, so two
sweeps that both observe an absent checkpoint both inserted the singleton key
and one died with a unique violation. These regressions drive real PostgreSQL
sessions against the real checkpoint table.
"""
import asyncio
from datetime import datetime, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.scheduler import tasks
from app.scheduler.tasks import (
    _GENERATION_PROGRESSION_CHECKPOINT_KEY,
    _STUCK_GENERATION_CHECKPOINT_KEY,
)
from .conftest import new_id

pytestmark = pytest.mark.integration


def _factory(db_engine):
    return async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)


class _Row:
    def __init__(self, created_at, cursor_id):
        self.created_at = created_at
        self.id = cursor_id


async def _wipe_checkpoints(db_engine, keys):
    factory = _factory(db_engine)
    async with factory() as session:
        await session.execute(text("SELECT set_config('app.is_system_context', 'true', true)"))
        await session.execute(
            text("DELETE FROM core.scheduler_checkpoint WHERE checkpoint_key = ANY(:keys)"),
            {"keys": list(keys)},
        )
        await session.commit()


async def _read_checkpoint(db_engine, key):
    factory = _factory(db_engine)
    async with factory() as session:
        await session.execute(text("SELECT set_config('app.is_system_context', 'true', true)"))
        return (
            await session.execute(
                text(
                    "SELECT cursor_id FROM core.scheduler_checkpoint "
                    "WHERE checkpoint_key = :key"
                ),
                {"key": key},
            )
        ).scalars().all()


@pytest.mark.asyncio
async def test_concurrent_absent_checkpoint_creation_does_not_duplicate(db_engine):
    """Two transactions creating the missing singleton must both succeed."""
    await _wipe_checkpoints(db_engine, [_STUCK_GENERATION_CHECKPOINT_KEY])
    factory = _factory(db_engine)
    first_row = _Row(datetime(2026, 1, 1, tzinfo=timezone.utc), new_id("gen"))
    second_row = _Row(datetime(2026, 1, 2, tzinfo=timezone.utc), new_id("gen"))

    async def writer(row):
        async with factory() as session:
            await session.execute(text("SELECT set_config('app.is_system_context', 'true', true)"))
            await tasks._save_stuck_generation_cursor(session, row)
            await session.commit()

    try:
        # No barrier: both transactions begin before either commits, exactly the
        # interleaving two concurrent sweeps produce.
        await asyncio.gather(writer(first_row), writer(second_row))

        cursor_ids = await _read_checkpoint(db_engine, _STUCK_GENERATION_CHECKPOINT_KEY)
        assert len(cursor_ids) == 1, "a concurrent sweep duplicated the singleton checkpoint row"
        assert cursor_ids[0] in {first_row.id, second_row.id}
    finally:
        await _wipe_checkpoints(db_engine, [_STUCK_GENERATION_CHECKPOINT_KEY])


@pytest.mark.asyncio
async def test_existing_checkpoint_is_updated_in_place_not_recreated(db_engine):
    """An existing checkpoint keeps one row and the latest cursor is durable."""
    await _wipe_checkpoints(
        db_engine, [_STUCK_GENERATION_CHECKPOINT_KEY, _GENERATION_PROGRESSION_CHECKPOINT_KEY]
    )
    factory = _factory(db_engine)
    async with factory() as seed:
        await seed.execute(text("SELECT set_config('app.is_system_context', 'true', true)"))
        await seed.execute(
            text(
                "INSERT INTO core.scheduler_checkpoint "
                "(checkpoint_key, cursor_created_at, cursor_id) "
                "VALUES (:key, :created_at, :cursor_id)"
            ),
            {
                "key": _STUCK_GENERATION_CHECKPOINT_KEY,
                "created_at": datetime(2025, 12, 1, tzinfo=timezone.utc),
                "cursor_id": "gen_existing_cursor",
            },
        )
        await seed.commit()

    new_row = _Row(datetime(2026, 1, 3, tzinfo=timezone.utc), new_id("gen"))
    try:
        async with factory() as session:
            await session.execute(text("SELECT set_config('app.is_system_context', 'true', true)"))
            await tasks._save_stuck_generation_cursor(session, new_row)
            await session.commit()

        rows = await _read_checkpoint(db_engine, _STUCK_GENERATION_CHECKPOINT_KEY)
        assert len(rows) == 1
        assert rows[0] == new_row.id
    finally:
        await _wipe_checkpoints(db_engine, [_STUCK_GENERATION_CHECKPOINT_KEY])


@pytest.mark.asyncio
async def test_progression_checkpoint_seeds_conflict_safely_when_absent(db_engine):
    """The progression scan creates its cursor row without a duplicate-key race."""
    await _wipe_checkpoints(db_engine, [_GENERATION_PROGRESSION_CHECKPOINT_KEY])
    factory = _factory(db_engine)

    async def ensure():
        async with factory() as session:
            await session.execute(text("SELECT set_config('app.is_system_context', 'true', true)"))
            checkpoint = await tasks._locked_checkpoint(
                session, _GENERATION_PROGRESSION_CHECKPOINT_KEY
            )
            await session.commit()
            return checkpoint is not None

    try:
        results = await asyncio.gather(ensure(), ensure())
        assert all(results)
        rows = await _read_checkpoint(db_engine, _GENERATION_PROGRESSION_CHECKPOINT_KEY)
        assert len(rows) == 1
    finally:
        await _wipe_checkpoints(db_engine, [_GENERATION_PROGRESSION_CHECKPOINT_KEY])
