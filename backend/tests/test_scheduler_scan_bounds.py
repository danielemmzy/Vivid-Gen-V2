"""T11A: the reconciliation sweep's discovery scan is bounded.

`list_stuck` feeds `sweep_stuck_generations`, which makes one provider status
call per row. An unbounded scan after an incident would load the whole backlog
and hammer the provider in a single pass; the query must stay limited and must
only select non-terminal rows.
"""
from __future__ import annotations

import pytest
from sqlalchemy.dialects import postgresql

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

    async def execute(self, statement):
        self.statement = statement
        return _ScalarResult()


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
