"""Leader election for the standalone scheduler (T11A).

`app/scheduler/leader.py` has shipped since the initial architecture commit but
had no tests. These pin its current semantics:

* the first instance to `SET NX` the lock becomes leader and keeps renewing;
* a second instance gets `False` and must never start the sweep;
* renewal only extends the lock while it still holds *its own* token;
* an expired lock can be acquired by a new instance;
* a lock replaced by another instance stops renewal.

The last two tests cover the gap this investigation found: losing the lock
stops `_renew()`, but nothing tells `run_scheduler_loop` to step down, so a
demoted leader keeps sweeping until the process restarts. One test documents
today's behaviour; the `xfail(strict=True)` test states the invariant the fix
should satisfy.
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from app.scheduler import leader
from app.scheduler import scheduler as scheduler_module


class FakeRedis:
    """Minimal async stand-in for the single lock key the leader uses."""

    def __init__(self, *, locked_by: str | None = None) -> None:
        self.lock_key = leader._LOCK_KEY
        self.store: dict[str, str] = {}
        if locked_by is not None:
            self.store[self.lock_key] = locked_by
        self.set_calls: list[dict] = []
        self.expire_calls: list[tuple[str, int]] = []
        self.gets = 0
        self.before_get = None

    async def set(self, key, value, nx=False, ex=None):
        self.set_calls.append({"key": key, "value": value, "nx": nx, "ex": ex})
        if nx and key in self.store:
            return None
        self.store[key] = value
        return True

    async def get(self, key):
        self.gets += 1
        if self.before_get is not None:
            self.before_get(self)
        return self.store.get(key)

    async def expire(self, key, ttl):
        if key not in self.store:
            return False
        self.expire_calls.append((key, ttl))
        return True


def _install(monkeypatch, client: FakeRedis) -> None:
    monkeypatch.setattr(
        leader, "redis", SimpleNamespace(from_url=lambda *args, **kwargs: client)
    )


async def _drain(monkeypatch, stop_event: asyncio.Event, *tasks: asyncio.Task) -> None:
    stop_event.set()
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    # Let a renewal task that is mid-sleep observe the stop event.
    for _ in range(5):
        await asyncio.sleep(0)


async def test_first_instance_acquires_the_lock(monkeypatch):
    client = FakeRedis()
    _install(monkeypatch, client)
    stop_event = asyncio.Event()

    try:
        assert await leader.run_as_leader_or_wait(stop_event) is True
    finally:
        await _drain(monkeypatch, stop_event)

    set_call = client.set_calls[0]
    assert set_call["key"] == leader._LOCK_KEY
    assert set_call["nx"] is True
    assert set_call["ex"] == leader._LOCK_TTL_SECONDS
    assert client.store[leader._LOCK_KEY] == set_call["value"]


async def test_second_instance_detects_the_lock_and_stays_on_standby(monkeypatch):
    client = FakeRedis(locked_by="other-instance-token")
    _install(monkeypatch, client)
    stop_event = asyncio.Event()

    assert await leader.run_as_leader_or_wait(stop_event) is False

    assert client.store[leader._LOCK_KEY] == "other-instance-token"
    # A standby must not touch the lock it does not own.
    assert client.expire_calls == []
    assert client.gets == 0


async def test_renewal_extends_only_its_own_token(monkeypatch):
    client = FakeRedis()
    _install(monkeypatch, client)
    monkeypatch.setattr(leader, "_RENEW_INTERVAL_SECONDS", 0.005)
    stop_event = asyncio.Event()

    try:
        assert await leader.run_as_leader_or_wait(stop_event) is True
        await asyncio.sleep(0.15)
    finally:
        await _drain(monkeypatch, stop_event)

    assert client.expire_calls, "the leader must renew its lock"
    assert all(key == leader._LOCK_KEY for key, _ in client.expire_calls)
    assert all(ttl == leader._LOCK_TTL_SECONDS for _, ttl in client.expire_calls)
    # The token never changes, so renewal can never extend someone else's lock.
    token = client.set_calls[0]["value"]
    assert client.store[leader._LOCK_KEY] == token
    assert client.gets >= 2


async def test_expired_lock_allows_a_new_leader_to_take_over(monkeypatch):
    client = FakeRedis()
    _install(monkeypatch, client)
    stop_event = asyncio.Event()

    try:
        assert await leader.run_as_leader_or_wait(stop_event) is True
        first_token = client.set_calls[0]["value"]

        # The leader's TTL elapses without a successful renewal (crash/partition).
        client.store.clear()
        assert await leader.run_as_leader_or_wait(stop_event) is True
    finally:
        await _drain(monkeypatch, stop_event)

    second_token = client.set_calls[1]["value"]
    assert second_token != first_token
    assert client.store[leader._LOCK_KEY] == second_token


async def test_lock_replaced_by_another_instance_stops_renewal(monkeypatch):
    client = FakeRedis()
    _install(monkeypatch, client)
    monkeypatch.setattr(leader, "_RENEW_INTERVAL_SECONDS", 0.005)
    stop_event = asyncio.Event()

    def steal_after_first_renewal(fake: FakeRedis) -> None:
        if fake.gets == 2:
            fake.store[fake.lock_key] = "new-leader-token"

    client.before_get = steal_after_first_renewal

    try:
        assert await leader.run_as_leader_or_wait(stop_event) is True
        await asyncio.sleep(0.15)
        renewals_after_loss = len(client.expire_calls)
        gets_after_loss = client.gets
        await asyncio.sleep(0.1)
    finally:
        await _drain(monkeypatch, stop_event)

    # Once the token no longer matches, `_renew` returns: no more GET or EXPIRE.
    assert len(client.expire_calls) == renewals_after_loss
    assert client.gets == gets_after_loss


async def _run_demotion_scenario(monkeypatch) -> dict:
    """Acquire leadership, run the real sweep loop, then let the lock be stolen.

    Returns counters captured at the moment renewal first saw the foreign token.
    """
    client = FakeRedis()
    _install(monkeypatch, client)
    monkeypatch.setattr(leader, "_RENEW_INTERVAL_SECONDS", 0.005)

    sweeps = {"count": 0, "at_loss": None, "gets_at_loss": None}

    async def fake_sweep() -> None:
        sweeps["count"] += 1

    async def noop() -> int:
        return 0

    monkeypatch.setattr(scheduler_module, "sweep_stuck_generations", fake_sweep)
    monkeypatch.setattr(scheduler_module, "purge_old_webhook_events", noop)
    monkeypatch.setattr(scheduler_module, "purge_old_previews", noop)
    monkeypatch.setattr(
        scheduler_module,
        "settings",
        SimpleNamespace(reconciliation_interval_seconds=0.005),
    )

    def steal_after_first_renewal(fake: FakeRedis) -> None:
        if fake.gets == 2:
            if sweeps["at_loss"] is None:
                sweeps["at_loss"] = sweeps["count"]
                sweeps["gets_at_loss"] = fake.gets
            fake.store[fake.lock_key] = "new-leader-token"

    client.before_get = steal_after_first_renewal

    stop_event = asyncio.Event()
    assert await leader.run_as_leader_or_wait(stop_event) is True
    loop_task = asyncio.create_task(scheduler_module.run_scheduler_loop(stop_event))

    await asyncio.sleep(0.3)
    sweeps["after_loss_sweeps"] = sweeps["count"]
    sweeps["gets_total"] = client.gets
    await _drain(monkeypatch, stop_event, loop_task)
    return sweeps


async def test_demoted_scheduler_keeps_sweeping_today(monkeypatch):
    """Documents the current gap, not a desired invariant.

    `_renew()` returns after logging `scheduler_lock_lost`, but the sweep loop
    only watches `stop_event`, which nothing sets on lock loss.
    """
    sweeps = await _run_demotion_scenario(monkeypatch)

    assert sweeps["at_loss"] is not None, "the scenario must actually lose the lock"
    assert sweeps["after_loss_sweeps"] > sweeps["at_loss"], (
        "T11A gap: the demoted leader kept sweeping after losing the lock — "
        "documented here so the fix can flip this assertion"
    )


@pytest.mark.xfail(
    strict=True,
    reason="T11A gap: losing the leader lock does not stop run_scheduler_loop yet",
)
async def test_lock_loss_should_stop_the_demoted_sweep(monkeypatch):
    sweeps = await _run_demotion_scenario(monkeypatch)

    assert sweeps["at_loss"] is not None
    # Desired invariant once lock loss is signalled to the loop: no further
    # sweep after the demotion is observed (at most the one already in flight).
    assert sweeps["after_loss_sweeps"] <= sweeps["at_loss"] + 1
