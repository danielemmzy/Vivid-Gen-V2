from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.core.constants import ShotStatus
from app.core.exceptions import ProductionQuoteApprovalRequiredError
from app.services.generation.service import GenerationService
from app.services.movie.service import MovieService
from app.services.production.budget_service import ProductionBudgetService


@pytest.mark.asyncio
async def test_budget_reservation_fails_before_database_or_credit_access():
    service = ProductionBudgetService(session=object())
    with pytest.raises(ProductionQuoteApprovalRequiredError):
        await service.reserve("production-unquoted")


@pytest.mark.asyncio
async def test_production_resume_fails_before_database_or_credit_access():
    service = ProductionBudgetService(session=object())
    with pytest.raises(ProductionQuoteApprovalRequiredError):
        await service.resume_after_failure("production-unquoted", additional_estimated_credits=50)


@pytest.mark.asyncio
async def test_direct_generation_service_fails_before_request_lookup_or_reservation():
    service = GenerationService.__new__(GenerationService)
    with pytest.raises(ProductionQuoteApprovalRequiredError):
        await service.create(
            user_id="synthetic-user",
            generation_type="text_to_video",
            model_id="synthetic-model",
            prompt="synthetic prompt",
            production_id="production-unquoted",
        )


@pytest.mark.asyncio
async def test_new_shot_submission_is_blocked_before_generation_side_effects():
    shot = SimpleNamespace(id="shot-1", generation_id=None, status=ShotStatus.PENDING)
    repo = SimpleNamespace(get_shot_owned_for_update=AsyncMock(return_value=shot))
    service = MovieService.__new__(MovieService)
    service.repo = repo
    service._submit_generation_for = AsyncMock()

    with pytest.raises(ProductionQuoteApprovalRequiredError):
        await service.submit_shot("synthetic-user", "project-1", "shot-1", idempotency_key="request-1")

    service._submit_generation_for.assert_not_awaited()


@pytest.mark.asyncio
async def test_shot_regeneration_is_blocked_before_prompt_or_generation_mutation():
    shot = SimpleNamespace(
        id="shot-1",
        generation_id="generation-old",
        status=ShotStatus.COMPLETED,
        prompt="original prompt",
    )
    repo = SimpleNamespace(get_shot_owned_for_update=AsyncMock(return_value=shot))
    service = MovieService.__new__(MovieService)
    service.repo = repo
    service._submit_generation_for = AsyncMock()

    with pytest.raises(ProductionQuoteApprovalRequiredError):
        await service.regenerate_shot(
            "synthetic-user", "project-1", "shot-1", prompt="new prompt", idempotency_key="request-2"
        )

    assert shot.prompt == "original prompt"
    service._submit_generation_for.assert_not_awaited()
