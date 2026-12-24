"""One refused financial record must not starve a later eligible refund."""
from unittest.mock import AsyncMock

from app.core.constants import GenerationStatus
from app.core.exceptions import ProductionBudgetNotFoundError
from app.scheduler import tasks
from tests.test_scheduler_sweep import Harness, _Session, _install, _row


def _no_cursor(harness) -> bool:
    """No cursor is claimed: the checkpoint row may exist with both columns empty."""
    checkpoint = harness.checkpoint
    if checkpoint is None:
        return True
    return checkpoint.cursor_created_at is None and checkpoint.cursor_id is None


async def test_refused_refund_is_rolled_back_reviewed_and_does_not_abort_page(monkeypatch):
    invalid = _row(GenerationStatus.RESERVING_CREDITS, row_id="bad-budget")
    valid = _row(GenerationStatus.RESERVING_CREDITS, row_id="valid-budget")
    harness = Harness()
    _install(monkeypatch, harness, rows=[invalid, valid])
    original_service = tasks.GenerationService
    rollback = AsyncMock()
    monkeypatch.setattr(_Session, "rollback", rollback, raising=False)

    class RefusingService(original_service):
        async def settle_reconciliation_failure(self, generation_id, **kwargs):
            if generation_id == invalid.id:
                raise ProductionBudgetNotFoundError("Contained missing production budget")
            return await super().settle_reconciliation_failure(generation_id, **kwargs)

    reviewed = []

    async def record_review(generation_id, error_type):
        reviewed.append((generation_id, error_type))
        invalid.metadata_json = {"reconciliation": {"status": "required"}}

    monkeypatch.setattr(tasks, "GenerationService", RefusingService)
    monkeypatch.setattr(tasks, "_queue_financial_settlement_review", record_review, raising=False)
    result = await tasks.sweep_stuck_generations()
    assert result["repaired"] == 1
    assert invalid.status == GenerationStatus.RESERVING_CREDITS
    assert valid.status == GenerationStatus.REFUNDED
    assert [row[1] for row in harness.refunds] == [valid.id]
    rollback.assert_awaited_once()
    assert reviewed == [(invalid.id, "ProductionBudgetNotFoundError")]
    # The page covered the whole backlog, so the cursor is released rather
    # than left on the last row: a record written at that same instant would
    # otherwise be skipped by the next scan.
    assert _no_cursor(harness)
    await tasks.sweep_stuck_generations()
    assert [row[1] for row in harness.refunds] == [valid.id]


async def test_review_persistence_failure_keeps_unresolved_record_eligible_and_continues(
    monkeypatch, capsys,
):
    """A failing review write is a second isolated boundary, not a page abort."""
    invalid = _row(GenerationStatus.RESERVING_CREDITS, row_id="bad-budget")
    valid = _row(GenerationStatus.RESERVING_CREDITS, row_id="valid-budget")
    harness = Harness()
    _install(monkeypatch, harness, rows=[invalid, valid])
    original_service = tasks.GenerationService
    refusing = True

    class RefusingService(original_service):
        async def settle_reconciliation_failure(self, generation_id, **kwargs):
            if refusing and generation_id == invalid.id:
                raise ProductionBudgetNotFoundError("Contained missing production budget")
            return await super().settle_reconciliation_failure(generation_id, **kwargs)

    async def unavailable_review(_generation_id, _error_type):
        raise RuntimeError("review database unavailable: secret-detail")

    monkeypatch.setattr(tasks, "GenerationService", RefusingService)
    monkeypatch.setattr(tasks, "_queue_financial_settlement_review", unavailable_review, raising=False)

    first = await tasks.sweep_stuck_generations()
    logged = capsys.readouterr().out

    # The refused record is not settled, the later valid record is, and the
    # cursor cannot advance past the record whose disposition was not saved.
    assert first["repaired"] == 1
    assert invalid.status == GenerationStatus.RESERVING_CREDITS
    assert valid.status == GenerationStatus.REFUNDED
    assert [row[1] for row in harness.refunds] == [valid.id]
    assert harness.rollbacks >= 1
    assert _no_cursor(harness)
    assert "reconciliation_financial_refusal_review_failed" in logged
    assert "secret-detail" not in logged

    # A later sweep retries the unresolved record without duplicating the
    # already-settled valid refund.
    second = await tasks.sweep_stuck_generations()
    assert second["repaired"] == 0
    assert [row[1] for row in harness.refunds] == [valid.id]

    # Once authoritative financial preconditions are restored, the previously
    # unresolved record settles exactly once on a later sweep.
    refusing = False
    third = await tasks.sweep_stuck_generations()
    assert third["repaired"] == 1
    assert invalid.status == GenerationStatus.REFUNDED
    assert [row[1] for row in harness.refunds] == [valid.id, invalid.id]
    # Nothing remains unresolved, so the completed sweep leaves no cursor.
    assert _no_cursor(harness)
