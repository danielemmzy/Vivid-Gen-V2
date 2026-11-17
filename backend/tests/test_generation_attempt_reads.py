from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.core.constants import GenerationAttemptStatus
from app.services.generation.service import GenerationService


class _AggregateResult:
    def __init__(self, latest_number: int) -> None:
        self.latest_number = latest_number

    def scalar_one(self) -> int:
        return self.latest_number


class _Session:
    def __init__(self, latest_number: int) -> None:
        self.latest_number = latest_number
        self.statements = []
        self.added = []
        self.flushed = False

    async def execute(self, statement):
        self.statements.append(statement)
        return _AggregateResult(self.latest_number)

    def add(self, value) -> None:
        self.added.append(value)

    async def flush(self) -> None:
        self.flushed = True


@pytest.mark.asyncio
@pytest.mark.parametrize("latest_number", [2, 25])
async def test_record_attempt_reads_only_next_attempt_number(latest_number: int) -> None:
    session = _Session(latest_number)
    service = GenerationService(session)  # type: ignore[arg-type]

    attempt = await service._record_attempt(
        generation_id="gen_1",
        production_id=None,
        production_task_id=None,
        user_id="user_1",
        provider="fake",
        model_id="model_1",
        status=GenerationAttemptStatus.SUCCEEDED,
    )

    assert attempt.attempt_number == latest_number + 1
    assert session.added == [attempt]
    assert session.flushed is True
    assert len(session.statements) == 1
    sql = str(session.statements[0]).lower()
    assert "max(" in sql
    assert "generation_attempt.attempt_number" in sql
