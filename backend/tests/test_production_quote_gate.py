from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.core.constants import ShotStatus
from app.core.constants import ProductionStatus, ProductionTaskStatus, ProductionTaskType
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


@pytest.mark.asyncio
async def test_project_generate_route_cannot_reserve_or_enqueue_without_quote(monkeypatch):
    from app.routers import projects

    production = SimpleNamespace(
        id="production-1",
        status=ProductionStatus.APPROVED,
        execution_status=ProductionStatus.APPROVED,
        started_at=None,
    )
    project = SimpleNamespace(current_production_id=production.id, metadata_json={})
    session = SimpleNamespace(get=AsyncMock(return_value=production), commit=AsyncMock())
    enqueue = AsyncMock()
    monkeypatch.setattr(projects, "_get_owned_or_404", AsyncMock(return_value=project))
    monkeypatch.setattr("app.services.entitlements.enforce_production_concurrency", AsyncMock())
    monkeypatch.setattr(projects, "start_production", enqueue)

    with pytest.raises(ProductionQuoteApprovalRequiredError):
        await projects.generate_project("project-1", "synthetic-user", session)

    session.commit.assert_not_awaited()
    enqueue.assert_not_awaited()
    assert production.status == ProductionStatus.APPROVED


@pytest.mark.asyncio
async def test_production_start_route_cannot_reserve_or_enqueue_without_quote(monkeypatch):
    from app.routers import productions

    production = SimpleNamespace(
        id="production-1",
        status=ProductionStatus.APPROVED,
        execution_status=ProductionStatus.APPROVED,
        started_at=None,
    )
    session = SimpleNamespace(commit=AsyncMock(), execute=AsyncMock())
    enqueue = AsyncMock()
    monkeypatch.setattr(productions, "_get_owned_production_or_404", AsyncMock(return_value=production))
    monkeypatch.setattr("app.services.entitlements.enforce_production_concurrency", AsyncMock())
    monkeypatch.setattr(productions, "start_production", enqueue)

    with pytest.raises(ProductionQuoteApprovalRequiredError):
        await productions.start_production_endpoint("production-1", "synthetic-user", session)

    session.commit.assert_not_awaited()
    enqueue.assert_not_awaited()
    assert production.status == ProductionStatus.APPROVED


@pytest.mark.asyncio
async def test_production_resume_route_cannot_reset_tasks_or_enqueue_without_quote(monkeypatch):
    from app.routers import productions

    production = SimpleNamespace(id="production-1", status=ProductionStatus.FAILED)
    failed_task = SimpleNamespace(
        id="task-1",
        type=ProductionTaskType.SCENE,
        status=ProductionTaskStatus.FAILED,
        shot_id=None,
    )
    session = SimpleNamespace(execute=AsyncMock(), commit=AsyncMock())
    enqueue = AsyncMock()
    monkeypatch.setattr(productions, "_get_owned_production_or_404", AsyncMock(return_value=production))
    monkeypatch.setattr(productions.dag, "list_tasks_for_production", AsyncMock(return_value=[failed_task]))
    monkeypatch.setattr(ProductionBudgetService, "get_for_production", AsyncMock(return_value=None))
    monkeypatch.setattr(productions, "start_production", enqueue)

    with pytest.raises(ProductionQuoteApprovalRequiredError):
        await productions.resume_production_endpoint("production-1", None, "synthetic-user", session)

    session.commit.assert_not_awaited()
    session.execute.assert_not_awaited()
    enqueue.assert_not_awaited()
    assert production.status == ProductionStatus.FAILED
    assert failed_task.status == ProductionTaskStatus.FAILED
