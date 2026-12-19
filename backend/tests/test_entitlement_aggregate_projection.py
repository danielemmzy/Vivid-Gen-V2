import pytest

from app.services.entitlements import get_monthly_usage, get_user_entitlement
from app.models.project import Project
from app.models.production_plan import ProductionPlanRecord
from app.models.user_entitlement import UserEntitlement


class _Rows:
    def __init__(self, *, first=None, scalar=None, values=()):
        self._first = first
        self._scalar = scalar
        self._values = list(values)

    def first(self):
        return self._first

    def scalar_one(self):
        return self._scalar

    def scalars(self):
        return self

    def all(self):
        return self._values


class _Session:
    def __init__(self):
        self.statements = []

    async def execute(self, statement):
        self.statements.append(statement)
        if len(self.statements) == 1:
            return _Rows(first=(12, 2))
        if len(self.statements) == 2:
            return _Rows(first=(18, 1))
        if len(self.statements) == 3:
            return _Rows(values=[{"duration_seconds": 30}, {"duration_seconds": 7}])
        if len(self.statements) == 4:
            return _Rows(scalar=1)
        raise AssertionError('unexpected statement')

    async def get(self, model, user_id):
        raise AssertionError('entitlement should use a narrow projection')


@pytest.mark.asyncio
async def test_monthly_usage_uses_scalar_aggregates_and_plan_projection():
    session = _Session()

    result = await get_monthly_usage(session, 'user-1')

    assert result['video_seconds_used'] == 67
    assert result['generations_counted'] == 3
    assert result['reserved_project_seconds'] == 37
    project_statement = session.statements[1]
    plan_statement = session.statements[2]
    assert Project.__table__ not in project_statement._raw_columns
    assert ProductionPlanRecord.__table__ not in plan_statement._raw_columns


@pytest.mark.asyncio
async def test_entitlement_reads_only_policy_columns():
    class Session:
        def __init__(self):
            self.statement = None

        async def execute(self, statement):
            self.statement = statement
            return _Rows(first=('creator', {'max_project_duration_seconds': 42}, None))

        async def get(self, *_args):
            raise AssertionError('session.get would load the complete entitlement row')

    session = Session()
    result = await get_user_entitlement(session, 'user-1')

    assert result['plan_key'] == 'creator'
    assert result['max_project_duration_seconds'] == 42
    assert UserEntitlement.__table__ not in session.statement._raw_columns
