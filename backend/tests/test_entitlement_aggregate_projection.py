from __future__ import annotations

import pytest
from sqlalchemy import Column
from sqlalchemy.dialects import postgresql

from app.services.entitlements import get_monthly_usage, get_user_entitlement


class _Result:
    def __init__(self, value):
        self.value = value

    def first(self):
        return self.value

    def scalars(self):
        return self

    def all(self):
        return self.value

    def scalar_one(self):
        return self.value


class _Session:
    def __init__(self, results):
        self.results = iter(results)
        self.statements = []

    async def execute(self, statement):
        self.statements.append(statement)
        return _Result(next(self.results))


def _sql(statement) -> str:
    return str(statement.compile(dialect=postgresql.dialect()))


@pytest.mark.asyncio
async def test_monthly_usage_uses_scalar_aggregates_and_plan_projection():
    # One result per query, in execution order: standalone totals, project
    # totals (sum, count), reserved plan_json rows, active-generation count.
    session = _Session([(8, 2), (4, 1), [{"duration_seconds": 4}], 3])

    result = await get_monthly_usage(session, "user-1")

    assert result["video_seconds_used"] == 16
    assert result["generations_counted"] == 3
    assert result["reserved_project_seconds"] == 4

    project_stmt = session.statements[1]
    assert "sum(" in _sql(project_stmt) and "output_duration_seconds" in _sql(project_stmt)
    # Aggregate-only projection: the query must not hydrate project rows.
    assert not any(isinstance(column, Column) for column in project_stmt.selected_columns)

    plan_stmt = session.statements[2]
    assert "production_plan.plan_json" in _sql(plan_stmt)
    # Only the JSON column is transferred, not the whole plan row.
    assert [column.key for column in plan_stmt.selected_columns] == ["plan_json"]


@pytest.mark.asyncio
async def test_entitlement_reads_only_policy_columns():
    session = _Session([("creator", {"monthly_video_seconds": 99}, None)])

    result = await get_user_entitlement(session, "user-1")

    assert result["plan_key"] == "creator"
    assert result["monthly_video_seconds"] == 99
    # Policy columns only: no full ORM row materialization.
    statement = session.statements[0]
    assert [column.key for column in statement.selected_columns] == ["plan_key", "overrides", "updated_at"]
