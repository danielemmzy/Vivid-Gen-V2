from __future__ import annotations

import pytest
from sqlalchemy.dialects import postgresql

from app.services.generation.service import GenerationService


class _ScalarResult:
    def __init__(self, value: int):
        self.value = value

    def scalar_one(self) -> int:
        return self.value


class _Session:
    def __init__(self, value: int):
        self.value = value
        self.statement = None
        self.added = None

    async def execute(self, statement):
        self.statement = statement
        return _ScalarResult(self.value)

    def add(self, value):
        self.added = value

    async def flush(self):
        pass


def _sql(statement) -> str:
    return str(statement.compile(dialect=postgresql.dialect()))


@pytest.mark.asyncio
async def test_record_attempt_counts_without_loading_prior_attempts():
    session = _Session(value=2)

    attempt = await GenerationService(session)._record_attempt(
        generation_id="generation-1",
        production_id=None,
        production_task_id=None,
        user_id="user-1",
        provider="fake",
        model_id="model-1",
        status="submitted",
    )

    assert attempt.attempt_number == 3
    sql = _sql(session.statement)
    assert "count(core.generation_attempt.id)" in sql
    assert "SELECT core.generation_attempt.id" not in sql
