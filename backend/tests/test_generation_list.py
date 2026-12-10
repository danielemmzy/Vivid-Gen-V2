"""`GET /generations` page contract.

The library used to fetch a fixed 100 rows with no signal that older work
existed. These tests pin the two things a client needs: an exact `has_more`
flag and bound query parameters, without touching PostgreSQL.
"""
from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient

from app.dependencies import current_user_id, db_session, require_verified_email
from app.main import app
from app.services.generation.service import GenerationService


class FakeGenerationService:
    rows: list = []
    has_more = False
    next_cursor: str | None = None
    calls: list[tuple[str, int, int | None, str | None, str | None, str | None, str]] = []

    def __init__(self, _session) -> None:
        pass

    async def list_for_user(
        self,
        user_id: str,
        *,
        limit: int = 50,
        offset: int | None = 0,
        cursor: str | None = None,
        query: str | None = None,
        generation_type: str | None = None,
        status: str = "all",
    ):
        FakeGenerationService.calls.append((user_id, limit, offset, cursor, query, generation_type, status))
        return FakeGenerationService.rows, FakeGenerationService.has_more, FakeGenerationService.next_cursor


@pytest.fixture()
def api(monkeypatch):
    async def verified() -> None:
        return None

    async def user() -> str:
        return "user_list_test"

    async def session():
        yield None

    app.dependency_overrides[require_verified_email] = verified
    app.dependency_overrides[current_user_id] = user
    app.dependency_overrides[db_session] = session
    monkeypatch.setattr("app.routers.generations.GenerationService", FakeGenerationService)
    FakeGenerationService.rows = []
    FakeGenerationService.has_more = False
    FakeGenerationService.next_cursor = None
    FakeGenerationService.calls = []
    try:
        yield AsyncClient(transport=ASGITransport(app=app), base_url="http://test")
    finally:
        app.dependency_overrides.pop(require_verified_email, None)
        app.dependency_overrides.pop(current_user_id, None)
        app.dependency_overrides.pop(db_session, None)


@pytest.mark.asyncio
async def test_default_page_is_bounded_and_reports_no_extra_page(api):
    response = await api.get("/api/v1/generations")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["generations"] == []
    assert body["limit"] == 50
    assert body["offset"] == 0
    assert body["has_more"] is False
    assert body["next_cursor"] is None
    assert FakeGenerationService.calls == [("user_list_test", 50, 0, None, None, None, "all")]


@pytest.mark.asyncio
async def test_has_more_and_offset_are_passed_through(api):
    FakeGenerationService.has_more = True

    response = await api.get("/api/v1/generations?limit=25&offset=50")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["limit"] == 25
    assert body["offset"] == 50
    assert body["has_more"] is True
    assert FakeGenerationService.calls == [("user_list_test", 25, 50, None, None, None, "all")]


@pytest.mark.asyncio
async def test_cursor_request_is_forwarded_and_next_cursor_is_returned(api):
    FakeGenerationService.next_cursor = "opaque-next-page"

    response = await api.get("/api/v1/generations?limit=2&cursor=opaque-current-page")

    assert response.status_code == 200, response.text
    assert response.json()["next_cursor"] == "opaque-next-page"
    assert FakeGenerationService.calls == [
        ("user_list_test", 2, None, "opaque-current-page", None, None, "all")
    ]


@pytest.mark.asyncio
async def test_cursor_cannot_be_combined_with_nonzero_offset(api):
    response = await api.get("/api/v1/generations?offset=5&cursor=opaque-current-page")

    assert response.status_code == 400
    assert FakeGenerationService.calls == []


@pytest.mark.asyncio
async def test_search_and_facets_are_passed_to_user_scoped_service(api):
    response = await api.get(
        "/api/v1/generations?limit=20&offset=40&q=launch%20film&type=text_to_video&status=processing"
    )

    assert response.status_code == 200, response.text
    assert FakeGenerationService.calls == [
        ("user_list_test", 20, 40, None, "launch film", "text_to_video", "processing")
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("query", ["status=unknown", "type=" + "a" * 129, "q=" + "a" * 201])
async def test_invalid_generation_filters_are_rejected(api, query: str):
    response = await api.get(f"/api/v1/generations?{query}")

    assert response.status_code == 422, response.text


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "query",
    ["limit=0", "limit=101", "limit=-1", "offset=-1"],
)
async def test_out_of_range_paging_is_rejected(api, query: str):
    response = await api.get(f"/api/v1/generations?{query}")

    assert response.status_code == 422, response.text
    assert FakeGenerationService.calls == []


@pytest.mark.asyncio
async def test_service_requests_one_extra_row_and_trims_it(monkeypatch):
    captured: dict[str, object] = {}

    class FakeRepository:
        async def list_for_user(self, user_id: str, *, limit: int, offset: int | None, cursor_after=None, query=None, generation_type=None, status="all"):
            captured.update(limit=limit, offset=offset, cursor_after=cursor_after, query=query, generation_type=generation_type, status=status)
            return [
                SimpleNamespace(id=str(index), created_at=datetime(2026, 12, 10, tzinfo=UTC))
                for index in range(limit)
            ]

    service = GenerationService.__new__(GenerationService)
    service.generations = FakeRepository()
    monkeypatch.setattr(
        "app.services.generation.service.to_response", lambda row: row.id
    )

    items, has_more, next_cursor = await service.list_for_user("user_list_test", limit=2, offset=0)

    assert items == ["0", "1"]
    assert has_more is True
    assert next_cursor
    assert captured == {"limit": 3, "offset": 0, "cursor_after": None, "query": None, "generation_type": None, "status": "all"}


@pytest.mark.asyncio
async def test_service_exact_page_has_no_more(monkeypatch):
    class FakeRepository:
        async def list_for_user(self, user_id: str, *, limit: int, offset: int | None, cursor_after=None, query=None, generation_type=None, status="all"):
            return [0, 1]

    service = GenerationService.__new__(GenerationService)
    service.generations = FakeRepository()
    monkeypatch.setattr(
        "app.services.generation.service.to_response", lambda row: row
    )

    items, has_more, next_cursor = await service.list_for_user("user_list_test", limit=2)

    assert items == [0, 1]
    assert has_more is False
    assert next_cursor is None
