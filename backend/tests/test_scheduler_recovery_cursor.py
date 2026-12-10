from __future__ import annotations

import importlib
import json
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from app.scheduler import tasks


@pytest.mark.asyncio
async def test_recovery_cursor_survives_a_fresh_sweep_process(monkeypatch):
    first = SimpleNamespace(
        id="gen_first",
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
        status="processing",
        provider_request_id="other_first",
        metadata_json={},
        model_id="model",
    )
    second = SimpleNamespace(
        id="gen_second",
        created_at=datetime(2026, 1, 2, tzinfo=UTC),
        status="processing",
        provider_request_id="other_second",
        metadata_json={},
        model_id="model",
    )

    class FakeRedis:
        def __init__(self):
            self.values = {}

        async def get(self, key):
            return self.values.get(key)

        async def set(self, key, value):
            self.values[key] = value

    redis = FakeRedis()
    calls = []

    class FakeRepository:
        def __init__(self, _session):
            pass

        async def list_stuck(self, _cutoff, cursor=None):
            calls.append(cursor)
            return [first] if cursor is None else [second]

    @asynccontextmanager
    async def system_session():
        yield object()

    def install_process_fakes():
        monkeypatch.setattr(tasks, "get_queue", lambda: _resolved(redis))
        monkeypatch.setattr(tasks, "system_session", system_session)
        monkeypatch.setattr(tasks, "GenerationRepository", FakeRepository)
        monkeypatch.setattr(
            tasks,
            "settings",
            SimpleNamespace(generation_provider="fake", stuck_generation_minutes=30),
        )

    install_process_fakes()
    await tasks.sweep_stuck_generations()
    importlib.reload(tasks)
    install_process_fakes()
    await tasks.sweep_stuck_generations()

    assert calls == [None, (first.created_at, first.id)]
    assert json.loads(redis.values[tasks._STUCK_GENERATION_CURSOR_KEY]) == {
        "created_at": second.created_at.isoformat(),
        "id": second.id,
    }


async def _resolved(value):
    return value
