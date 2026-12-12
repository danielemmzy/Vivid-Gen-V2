"""T11A queue instrumentation: every helper still enqueues exactly once, and
repeat hand-offs of the same (job, entity) inside the duplicate window are
counted separately so the duplicate-enqueue rate has a numerator and a
denominator. Behaviour (job name, entity, expiry, `_job_id`) is unchanged.
"""
from __future__ import annotations

import asyncio

import pytest

import app.jobs.queue as queue
from app.monitoring.metrics import (
    queue_enqueue_attempt_total,
    queue_enqueue_duplicate_total,
)


class _FakePool:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict]] = []

    async def enqueue_job(self, job_name, entity_id, **kwargs):
        self.calls.append((job_name, entity_id, kwargs))
        return object()


def _value(metric, job: str) -> float:
    return metric.labels(job=job)._value.get()


@pytest.fixture
def pool(monkeypatch):
    fake = _FakePool()

    async def _fake_get_queue():
        return fake

    monkeypatch.setattr(queue, "get_queue", _fake_get_queue)
    monkeypatch.setattr(queue, "_recent_enqueues", type(queue._recent_enqueues)())
    return fake


@pytest.mark.asyncio
async def test_finalize_uses_stable_job_identity_for_recovery_retries(pool):
    attempts_before = _value(queue_enqueue_attempt_total, "finalize_generation")

    await queue.enqueue_generation_finalize("gen-1")

    assert pool.calls == [(
        "finalize_generation",
        "gen-1",
        {"_expires": 3600, "_job_id": "generation-finalize:gen-1"},
    )]
    assert _value(queue_enqueue_attempt_total, "finalize_generation") - attempts_before == 1


@pytest.mark.asyncio
async def test_durable_job_ids_are_preserved_for_preview_and_planning(pool):
    await queue.enqueue_preview_render("render-1")
    await queue.enqueue_planning_job("job-1")

    assert pool.calls[0][0] == "run_preview_render"
    assert pool.calls[0][2]["_job_id"] == "preview:render-1"
    assert pool.calls[1][0] == "run_planning_job"
    assert pool.calls[1][2]["_job_id"] == "planning:job-1"


@pytest.mark.asyncio
async def test_preview_retry_uses_a_distinct_durable_attempt_identity(pool):
    await queue.enqueue_preview_render("render-1", attempt=2)
    assert pool.calls[0][2]["_job_id"] == "preview:render-1:attempt:2"


@pytest.mark.asyncio
async def test_repeated_finalize_has_same_arq_identity(pool):
    attempts_before = _value(queue_enqueue_attempt_total, "finalize_generation")
    duplicates_before = _value(queue_enqueue_duplicate_total, "finalize_generation")

    await queue.enqueue_generation_finalize("gen-2")
    await queue.enqueue_generation_finalize("gen-2")

    # ARQ receives the same identity so retries do not create parallel finalizers.
    assert len(pool.calls) == 2
    assert pool.calls[0][2]["_job_id"] == pool.calls[1][2]["_job_id"] == "generation-finalize:gen-2"
    assert _value(queue_enqueue_attempt_total, "finalize_generation") - attempts_before == 2
    assert _value(queue_enqueue_duplicate_total, "finalize_generation") - duplicates_before == 1


@pytest.mark.asyncio
async def test_distinct_entities_are_not_duplicates(pool):
    duplicates_before = _value(queue_enqueue_duplicate_total, "submit_generation")

    await queue.enqueue_generation_submission("gen-a")
    await queue.enqueue_generation_submission("gen-b")

    assert _value(queue_enqueue_duplicate_total, "submit_generation") == duplicates_before


@pytest.mark.asyncio
async def test_duplicate_window_expires(pool, monkeypatch):
    clock = {"now": 1000.0}
    monkeypatch.setattr(queue, "time", lambda: clock["now"])
    duplicates_before = _value(queue_enqueue_duplicate_total, "finalize_generation")

    await queue.enqueue_generation_finalize("gen-3")
    clock["now"] += queue._DUPLICATE_WINDOW_SECONDS + 1
    await queue.enqueue_generation_finalize("gen-3")

    assert _value(queue_enqueue_duplicate_total, "finalize_generation") == duplicates_before
    assert len(pool.calls) == 2


@pytest.mark.asyncio
async def test_failed_enqueue_counts_an_attempt_and_does_not_swallow_the_error(monkeypatch):
    attempts_before = _value(queue_enqueue_attempt_total, "finalize_generation")

    class _BrokenPool(_FakePool):
        def __init__(self):
            super().__init__()
            self.fail = True

        async def enqueue_job(self, job_name, entity_id, **kwargs):
            if self.fail:
                self.fail = False
                raise RuntimeError("redis unavailable")
            return await super().enqueue_job(job_name, entity_id, **kwargs)

    broken = _BrokenPool()

    async def _fake_get_queue():
        return broken

    monkeypatch.setattr(queue, "get_queue", _fake_get_queue)

    # The failure must reach the caller (queue durability is not hidden)...
    with pytest.raises(RuntimeError):
        await queue.enqueue_generation_finalize("gen-4")

    # ...the attempt is still measured...
    assert _value(queue_enqueue_attempt_total, "finalize_generation") - attempts_before == 1

    # ...and a later retry of the same entity is enqueued normally.
    await queue.enqueue_generation_finalize("gen-4")
    assert broken.calls == [(
        "finalize_generation",
        "gen-4",
        {"_expires": 3600, "_job_id": "generation-finalize:gen-4"},
    )]


@pytest.mark.asyncio
async def test_get_queue_creates_one_pool_under_concurrent_first_calls(monkeypatch):
    created = []

    async def fake_create_pool(_settings):
        created.append(1)
        await asyncio.sleep(0)
        return object()

    monkeypatch.setattr(queue, "_pool", None)
    monkeypatch.setattr(queue, "_pool_lock", None)
    monkeypatch.setattr(queue, "create_pool", fake_create_pool)

    pools = await asyncio.gather(*(queue.get_queue() for _ in range(5)))

    assert len(created) == 1
    assert all(pool is pools[0] for pool in pools)

@pytest.mark.asyncio
async def test_provider_cancellation_uses_stable_job_identity(pool):
    await queue.enqueue_provider_cancellation("gen-cancel-1")

    assert pool.calls == [(
        "cancel_generation_provider",
        "gen-cancel-1",
        {"_expires": 3600, "_job_id": "cancel-generation:gen-cancel-1"},
    )]
