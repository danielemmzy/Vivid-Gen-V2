"""T11A: the reconciliation sweep's discovery scan is bounded.

`list_stuck` feeds `sweep_stuck_generations`, which makes one provider status
call per row. An unbounded scan after an incident would load the whole backlog
and hammer the provider in a single pass; the query must stay limited and must
only select non-terminal rows.
"""
from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlalchemy.dialects import postgresql

from app.repository import generations as generations_module
from app.repository.generations import GenerationRepository

STUCK_SCAN_LIMIT = 200


class _ScalarResult:
    def scalar_one(self):
        return 0

    def scalars(self):
        return self

    def all(self):
        return []


class _Session:
    def __init__(self):
        self.statement = None
        self.rows = []

    async def execute(self, statement):
        self.statement = statement
        return _ScalarResultWithRows(self.rows)


class _ScalarResultWithRows(_ScalarResult):
    def __init__(self, rows):
        self.rows = rows

    def all(self):
        return self.rows


def _sql(statement) -> str:
    return str(statement.compile(dialect=postgresql.dialect()))


@pytest.mark.asyncio
async def test_stuck_generation_scan_is_bounded_and_status_filtered():
    session = _Session()

    await GenerationRepository(session).list_stuck(cutoff="2026-01-01T00:00:00Z")

    sql = _sql(session.statement)
    assert "LIMIT" in sql
    assert "generation.status IN" in sql
    assert "generation.created_at <" in sql
    # The sweep must not page through the whole backlog in one pass.
    assert session.statement._limit_clause is not None
    assert session.statement._limit_clause.value == STUCK_SCAN_LIMIT


@pytest.mark.asyncio
async def test_stuck_generation_scan_advances_past_prior_batch(monkeypatch):
    """An unchanged oldest batch must not monopolize every recovery sweep."""
    monkeypatch.setattr(generations_module, "_stuck_scan_cursor", None, raising=False)
    first = type(
        "GenerationRow",
        (),
        {"created_at": datetime(2026, 1, 1, tzinfo=UTC), "id": "gen_first"},
    )()
    session = _Session()
    session.rows = [first]

    await GenerationRepository(session).list_stuck(cutoff="2026-01-02T00:00:00Z")
    assert generations_module._stuck_scan_cursor == (first.created_at, first.id)

    next_session = _Session()
    next_session.rows = [
        type(
            "GenerationRow",
            (),
            {"created_at": datetime(2026, 1, 1, 0, 0, 1, tzinfo=UTC), "id": "gen_next"},
        )()
    ]
    await GenerationRepository(next_session).list_stuck(cutoff="2026-01-02T00:00:00Z")

    sql = _sql(next_session.statement)
    assert "generation.created_at >" in sql
    assert "generation.id >" in sql
