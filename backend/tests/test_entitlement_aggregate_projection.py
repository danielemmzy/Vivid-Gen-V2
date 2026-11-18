from __future__ import annotations

import pytest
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
    session = _Session([(12, 2), [{"duration_seconds": 4}], 3])

    result = await get_monthly_usage(session, "user-1")

    assert result["video_seconds_used"] == 12
    assert result["generations_counted"] == 2
    assert result["reserved_project_seconds"] == 4
    sql = [_sql(statement) for statement in session.statements]
    assert "sum(project.output_duration_seconds)" in sql[1]
    assert "SELECT project.id" not in sql[1]
    assert "production_plan.plan_json" in sql[2]
    assert "SELECT production_plan.id" not in sql[2]


@pytest.mark.asyncio
async def test_entitlement_reads_only_policy_columns():
    session = _Session([("creator", {"monthly_video_seconds": 99}, None)])

    result = await get_user_entitlement(session, "user-1")

    assert result["plan_key"] == "creator"
    assert result["monthly_video_seconds"] == 99
    sql = _sql(session.statements[0])
    assert "user_entitlement.plan_key" in sql
    assert "user_entitlement.overrides" in sql
    assert "SELECT user_entitlement.user_id" not in sql
