from __future__ import annotations

import importlib
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import ClassVar

import pytest
from app.models.scheduler_checkpoint import SchedulerCheckpoint
from app.scheduler import tasks


class _Result:
    def __init__(self, value):
        self._value = value

    def scalar_one_or_none(self):
        return self._value


@pytest.mark.asyncio
async def test_recovery_cursor_is_persisted_in_scheduler_checkpoint():
    """The reconciliation cursor survives scheduler module/process restarts."""

    class FakeDatabase:
        checkpoints: ClassVar[dict[str, SchedulerCheckpoint]] = {}

        class Session:
            async def get(self, model, key, **kwargs):
                assert model is SchedulerCheckpoint
                if kwargs:
                    assert kwargs == {"with_for_update": True}
                return database.checkpoints.get(key)

            async def execute(self, statement, *args, **kwargs):
                params = statement.compile().params
                key = next(
                    (value for value in params.values()
                     if isinstance(value, str) and value.endswith("scan:v1")),
                    None,
                )
                if database.checkpoints.get(key) is None:
                    database.checkpoints[key] = SchedulerCheckpoint(checkpoint_key=key)
                return _Result(database.checkpoints[key])

            def add(self, checkpoint):
                database.checkpoints[checkpoint.checkpoint_key] = checkpoint

        def session(self):
            return self.Session()

    database = FakeDatabase()
    first = SimpleNamespace(
        id="gen_first",
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    await tasks._save_stuck_generation_cursor(database.session(), first)
    assert await tasks._load_stuck_generation_cursor(database.session()) == (
        first.created_at,
        first.id,
    )

    # Module memory is discarded; the persisted row remains authoritative.
    reloaded_tasks = importlib.reload(tasks)
    assert await reloaded_tasks._load_stuck_generation_cursor(database.session()) == (
        first.created_at,
        first.id,
    )
