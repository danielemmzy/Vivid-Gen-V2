"""Production refund mirror authority; unit coverage, no external effects."""
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.core.exceptions import InvalidGenerationParamsError, ProductionBudgetNotFoundError
from app.services.production.budget_service import ProductionBudgetService


def service(budget=None, existing=None):
    session = SimpleNamespace(execute=AsyncMock(return_value=SimpleNamespace(
        scalar_one_or_none=lambda: existing,
    )))
    result = ProductionBudgetService(session)
    result._get_for_production_for_update = AsyncMock(return_value=budget)
    result._append_ledger = AsyncMock()
    return result


def budget():
    return SimpleNamespace(id="budget", user_id="owner", production_id="production", refunded_credits=0)


async def test_production_refund_requires_its_budget():
    subject = service()
    with pytest.raises(ProductionBudgetNotFoundError):
        await subject.record_refund("production", generation_id="generation", amount=4)
    subject._append_ledger.assert_not_awaited()


@pytest.mark.parametrize("amount", [3, 5])
async def test_existing_refund_must_match_amount(amount):
    row = budget()
    subject = service(row, SimpleNamespace(id="entry", amount=amount, budget_id=row.id, user_id=row.user_id))
    with pytest.raises(InvalidGenerationParamsError):
        await subject.record_refund("production", generation_id="generation", amount=4)
    assert row.refunded_credits == 0
    subject._append_ledger.assert_not_awaited()


async def test_matching_refund_replay_does_not_increment_counter():
    row = budget()
    row.refunded_credits = 4
    subject = service(row, SimpleNamespace(id="entry", amount=4, budget_id=row.id, user_id=row.user_id))
    await subject.record_refund("production", generation_id="generation", amount=4)
    assert row.refunded_credits == 4
    subject._append_ledger.assert_not_awaited()


async def test_standalone_generation_does_not_require_production_budget():
    subject = service()
    await subject.record_refund(None, generation_id="standalone", amount=4)
    subject._get_for_production_for_update.assert_not_awaited()


async def test_new_refund_mirrors_exact_amount():
    row = budget()
    subject = service(row)
    await subject.record_refund("production", generation_id="generation", amount=4)
    assert row.refunded_credits == 4
    subject._append_ledger.assert_awaited_once_with(
        row, type_="refund", amount=4, reference_type="generation", reference_id="generation",
    )
