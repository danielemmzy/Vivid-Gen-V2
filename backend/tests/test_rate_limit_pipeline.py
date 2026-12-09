"""The rate limiter must read its three windows in a single Redis round trip.

This is a performance contract with correctness attached: the previous shape
opened three separate pipelines (burst, sustained-per-endpoint, per-IP) on
every authenticated request, which measured 11.3 ms versus 3.85 ms for one
combined pipeline locally. The tests below pin both properties — one pipeline,
and the same limits/messages a caller saw before the merge.
"""
from __future__ import annotations

import pytest
from fastapi import HTTPException
from fastapi.datastructures import Headers
from fastapi import Request

from app.core.config import settings
from app.middleware import rate_limit as rate_limit_module


class _FakePipeline:
    def __init__(self, counts: tuple[int, int, int], calls: list[tuple[str, str]]) -> None:
        self._counts = counts
        self._calls = calls

    def zremrangebyscore(self, key: str, _minimum: object, _maximum: object) -> None:
        self._calls.append(("zremrangebyscore", key))

    def zcard(self, key: str) -> None:
        self._calls.append(("zcard", key))

    def zadd(self, key: str, _mapping: dict[str, float]) -> None:
        self._calls.append(("zadd", key))

    def expire(self, key: str, _seconds: int) -> None:
        self._calls.append(("expire", key))

    async def execute(self) -> list[object]:
        replies: list[object] = []
        for count in self._counts:
            # One group per window: zremrangebyscore, zcard, zadd, expire.
            replies.extend([0, count, 1, True])
        return replies


class _FakeRedis:
    def __init__(self, counts: tuple[int, int, int] = (0, 0, 0)) -> None:
        self.counts = counts
        self.pipelines = 0
        self.calls: list[tuple[str, str]] = []

    def pipeline(self) -> _FakePipeline:
        self.pipelines += 1
        return _FakePipeline(self.counts, self.calls)


def _request(path: str = "/api/v1/projects") -> Request:
    return Request(
        {
            "type": "http",
            "method": "GET",
            "path": path,
            "headers": Headers({}).raw,
            "client": ("203.0.113.7", 4321),
            "query_string": b"",
        }
    )


@pytest.mark.asyncio
async def test_all_three_windows_share_one_redis_round_trip(monkeypatch):
    fake = _FakeRedis()
    monkeypatch.setattr(rate_limit_module, "_client", lambda: fake)

    await rate_limit_module.enforce_rate_limit(_request(), "user_1", endpoint="/projects")

    assert fake.pipelines == 1, "Three windows must be one MULTI/EXEC, not three round trips"
    touched = {key for command, key in fake.calls if command == "zcard"}
    assert touched == {
        "vividgen:ratelimit:burst:user_1",
        "vividgen:ratelimit:sustained:user_1:/projects",
        "vividgen:ratelimit:ip:203.0.113.7",
    }


@pytest.mark.asyncio
async def test_burst_limit_message_is_preserved(monkeypatch):
    fake = _FakeRedis(counts=(settings.rate_limit_burst + 1, 0, 0))
    monkeypatch.setattr(rate_limit_module, "_client", lambda: fake)

    with pytest.raises(HTTPException) as exc_info:
        await rate_limit_module.enforce_rate_limit(_request(), "user_1", endpoint="/projects")

    assert exc_info.value.status_code == 429
    assert "short burst" in exc_info.value.detail


@pytest.mark.asyncio
async def test_sustained_limit_message_is_preserved(monkeypatch):
    fake = _FakeRedis(counts=(0, settings.rate_limit_per_minute + 1, 0))
    monkeypatch.setattr(rate_limit_module, "_client", lambda: fake)

    with pytest.raises(HTTPException) as exc_info:
        await rate_limit_module.enforce_rate_limit(_request(), "user_1", endpoint="/projects")

    assert exc_info.value.status_code == 429
    assert exc_info.value.detail == "Rate limit exceeded — please slow down"


@pytest.mark.asyncio
async def test_ip_limit_message_is_preserved(monkeypatch):
    fake = _FakeRedis(counts=(0, 0, settings.rate_limit_per_ip_per_minute + 1))
    monkeypatch.setattr(rate_limit_module, "_client", lambda: fake)

    with pytest.raises(HTTPException) as exc_info:
        await rate_limit_module.enforce_rate_limit(_request(), "user_1", endpoint="/projects")

    assert exc_info.value.status_code == 429
    assert "origin" in exc_info.value.detail
