"""T11A: DB-free unit coverage for the reconciliation sweep's decision table.

`app.scheduler.tasks.sweep_stuck_generations` is the production safety net for
dropped webhooks and crashed workers. It can only be exercised end-to-end
against PostgreSQL (`tests/integration_recovered/`, currently skipped), so its
policy had no fast coverage at all. These tests pin the decisions without a
database, Redis, ARQ pool or provider call:

* POSTPROCESSING -> re-enqueue the finalize job;
* QUEUED with no provider id -> re-enqueue the submission job;
* PROCESSING with no provider id and `reconciliation.status == "required"`
  -> leave the reservation alone (no refund without provider evidence);
* abandoned RESERVING_CREDITS -> refund exactly `credits_reserved`, fail it,
  and commit;
* a row replaced by another process between scan and repair -> no double
  refund, no commit;
* provider pinning: a non-`fal` provider never polls a status API;
* fal COMPLETED -> retrieve and persist output before finalizing;
  ERROR/CANCELLED -> refund; in-progress -> leave;
* a provider status failure is logged and skipped, not raised, and does not
  abort the rest of the pass;
* the blocking provider client is called through `asyncio.to_thread`;
* the cutoff comes from `stuck_generation_minutes`;
* the sweep loop starts no new sweep once shutdown is requested.

All collaborators are fakes. `fal_client`, the ARQ enqueue helpers, the
repository, the credit service and `system_session` are replaced, so nothing
connects to any service.
"""

from __future__ import annotations

import asyncio
import threading
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fal_client.client import Completed, InProgress, Queued

from app.core.constants import GenerationStatus
from app.scheduler import scheduler as scheduler_module
from app.scheduler import tasks

FIXED_NOW = datetime(2026, 11, 23, 12, 0, 0, tzinfo=UTC)


class _Clock:
    """Frozen stand-in for the module's `datetime`."""

    @staticmethod
    def now(tz=None):
        return FIXED_NOW


class _ScalarResult:
    def __init__(self, value) -> None:
        self._value = value

    def scalar_one_or_none(self):
        return self._value


class _Session:
    """Fake session for the sweep's SQL.

    The scheduler seeds its singleton checkpoint with an insert-or-ignore and
    then locks the row, so `execute` has to model that: the checkpoint exists
    after the call exactly as the real table row would.
    """

    def __init__(self, harness: Harness) -> None:
        self._harness = harness

    async def commit(self) -> None:
        self._harness.commits += 1

    async def rollback(self) -> None:
        self._harness.rollbacks += 1

    async def execute(self, _statement, *_args, **_kwargs):
        if self._harness.checkpoint is None:
            from app.models.scheduler_checkpoint import SchedulerCheckpoint

            self._harness.checkpoint = SchedulerCheckpoint(
                checkpoint_key="scheduler-checkpoint"
            )
        return _ScalarResult(self._harness.checkpoint)

    async def get(self, _model, _key, **_kwargs):
        return self._harness.checkpoint

    def add(self, value) -> None:
        self._harness.checkpoint = value


class Harness:
    def __init__(self) -> None:
        self.stuck: list[SimpleNamespace] = []
        self.by_id: dict[str, SimpleNamespace] = {}
        self.finalize: list[str] = []
        self.submission: list[str] = []
        self.refunds: list[tuple[str, str, int, str]] = []
        self.commits = 0
        self.rollbacks = 0
        self.cutoffs: list[datetime] = []
        self.locked: list[str] = []
        self.status_calls: list[str] = []
        self.status_applications: list[str] = []
        self.status_threads: list[str] = []
        self.result_calls: list[tuple[str, str]] = []
        self.result_review_calls: list[tuple[str, str]] = []
        self.cancellation_settlements: list[tuple[str, str, datetime]] = []
        self.checkpoint = None


def _row(
    status: str,
    *,
    provider_request_id: str | None = None,
    metadata_json: dict | None = None,
    credits: int = 5,
    user_id: str = "user_sweep",
    row_id: str | None = None,
    model_id: str = "model_sweep",
) -> SimpleNamespace:
    return SimpleNamespace(
        id=row_id or f"gen_{uuid4().hex[:20]}",
        created_at=FIXED_NOW,
        model_id=model_id,
        user_id=user_id,
        status=status,
        provider_request_id=provider_request_id,
        metadata_json=metadata_json,
        credits_reserved=credits,
        credits_charged=0,
        error_code=None,
        failed_at=None,
    )


def _install(
    monkeypatch,
    harness: Harness,
    *,
    rows: list[SimpleNamespace],
    statuses: dict[str, object] | None = None,
    results: dict[str, object] | None = None,
    failing_request_ids: set[str] | None = None,
    failing_result_ids: set[str] | None = None,
    provider: str = "fake",
    stuck_minutes: int = 30,
    locked: dict[str, SimpleNamespace] | None = None,
) -> None:
    harness.stuck = rows
    harness.by_id = locked if locked is not None else {row.id: row for row in rows}
    statuses = statuses or {}
    results = results or {}
    failing = failing_request_ids or set()
    failing_results = failing_result_ids or set()

    class FakeRepository:
        def __init__(self, session) -> None:
            self.session = session

        async def list_stuck(self, cutoff, cursor=None):
            harness.cutoffs.append(cutoff)
            return list(harness.stuck)

        async def get_for_update(self, generation_id):
            harness.locked.append(generation_id)
            return harness.by_id.get(generation_id)

    class FakeCreditService:
        def __init__(self, session) -> None:
            self.session = session

        async def refund(self, user_id, generation_id, amount, description):
            harness.refunds.append((user_id, generation_id, amount, description))
            return 0

    class FakeGenerationService:
        def __init__(self, session) -> None:
            self.session = session

        async def settle_reconciliation_failure(
            self,
            generation_id,
            *,
            error_code,
            expected_status,
            expected_provider_request_id=None,
            provider_outcome=None,
        ):
            harness.locked.append(generation_id)
            row = harness.by_id.get(generation_id)
            if not row or row.status != expected_status:
                return False
            if (
                expected_provider_request_id is not None
                and row.provider_request_id != expected_provider_request_id
            ):
                return False
            if (
                expected_provider_request_id is not None
                and provider_outcome != "provider_terminal_failure"
            ):
                return False
            harness.refunds.append(
                (
                    row.user_id,
                    row.id,
                    row.credits_reserved,
                    f"Reconciliation refund: {error_code}",
                )
            )
            row.status = GenerationStatus.REFUNDED
            row.error_code = error_code
            row.failed_at = FIXED_NOW
            return True

        async def _settle_unsubmitted_cancellation(
            self,
            row,
            *,
            settled_by,
            requested_before,
        ):
            harness.cancellation_settlements.append((row.id, settled_by, requested_before))
            requested_at = datetime.fromisoformat(row.metadata_json["cancellation"]["requested_at"])
            if requested_at > requested_before:
                return False
            row.status = GenerationStatus.CANCELLED
            row.metadata_json["cancellation"]["settled_by"] = settled_by
            harness.refunds.append((row.user_id, row.id, row.credits_reserved, "cancelled"))
            await self.session.commit()
            return True

    @asynccontextmanager
    async def fake_system_session():
        yield _Session(harness)

    async def fake_finalize(generation_id: str) -> None:
        harness.finalize.append(generation_id)

    async def fake_submission(generation_id: str) -> None:
        harness.submission.append(generation_id)

    def fake_status(application, provider_request_id, with_logs=False):
        harness.status_applications.append(application)
        harness.status_calls.append(provider_request_id)
        harness.status_threads.append(threading.current_thread().name)
        if provider_request_id in failing:
            raise RuntimeError("provider status endpoint unavailable")
        return statuses[provider_request_id]

    def fake_result(application, provider_request_id):
        harness.result_calls.append((application, provider_request_id))
        if provider_request_id in failing_results:
            raise RuntimeError("provider result endpoint unavailable")
        return results[provider_request_id]

    async def fake_result_review(_session, generation_id, _model_id, _request_id, issue):
        harness.result_review_calls.append((generation_id, issue))
        return True

    monkeypatch.setattr(tasks, "system_session", fake_system_session)

    async def fake_review_queue(_generation_id: str, *, force=False) -> bool:
        # These decision-table tests cover whether an old unsubmitted
        # cancellation may settle. Persistent review queue writes require the
        # isolated PostgreSQL integration suite.
        return False

    monkeypatch.setattr(tasks, "_queue_unresolved_cancellation_review", fake_review_queue)
    monkeypatch.setattr(tasks, "_queue_provider_result_review", fake_result_review)
    monkeypatch.setattr(tasks, "GenerationRepository", FakeRepository)

    class FakeAIModelRepository:
        def __init__(self, session) -> None:
            self.session = session

        async def get(self, model_id):
            return SimpleNamespace(provider="fal", provider_model_id=f"fal-model:{model_id}")

    monkeypatch.setattr(tasks, "AIModelRepository", FakeAIModelRepository, raising=False)
    monkeypatch.setattr(tasks, "GenerationService", FakeGenerationService, raising=False)
    monkeypatch.setattr(tasks, "claim_lease_seconds", lambda: 16 * 60)
    monkeypatch.setattr(tasks, "enqueue_generation_finalize", fake_finalize)
    monkeypatch.setattr(tasks, "enqueue_generation_submission", fake_submission)

    async def no_pending_production_progressions():
        return 0

    monkeypatch.setattr(
        tasks,
        "recover_completed_generation_progressions",
        no_pending_production_progressions,
    )
    monkeypatch.setattr(
        tasks, "fal_client", SimpleNamespace(status=fake_status, result=fake_result)
    )
    monkeypatch.setattr(
        tasks,
        "settings",
        SimpleNamespace(
            generation_provider=provider,
            stuck_generation_minutes=stuck_minutes,
            unsubmitted_cancellation_expiry_minutes=60,
        ),
    )
    monkeypatch.setattr(tasks, "datetime", _Clock)


async def _run(monkeypatch, rows, **kwargs):
    harness = Harness()
    _install(monkeypatch, harness, rows=rows, **kwargs)
    result = await tasks.sweep_stuck_generations()
    return result, harness


async def test_postprocessing_is_reenqueued_for_finalize(monkeypatch):
    row = _row(GenerationStatus.POSTPROCESSING, provider_request_id="fal_1")

    result, harness = await _run(monkeypatch, [row])

    assert harness.finalize == [row.id]
    assert harness.submission == []
    assert harness.refunds == []
    assert result == {"stuck": 1, "recovered": 1, "repaired": 0}
    # A postprocessing row is recovered locally; no provider poll, no refund.
    assert harness.status_calls == []
    assert harness.commits == 1  # durable scan checkpoint only


async def test_queued_without_a_provider_id_is_reenqueued_for_submission(monkeypatch):
    row = _row(GenerationStatus.QUEUED)

    result, harness = await _run(monkeypatch, [row])

    assert harness.submission == [row.id]
    assert harness.finalize == []
    assert harness.refunds == []
    assert result == {"stuck": 1, "recovered": 1, "repaired": 0}


async def test_queued_with_a_live_submission_claim_is_not_reenqueued(monkeypatch):
    row = _row(
        GenerationStatus.QUEUED,
        metadata_json={
            "submission_claim": {
                "token": "live",
                "claimed_at": datetime.now(UTC).isoformat(),
            },
        },
    )

    result, harness = await _run(monkeypatch, [row])

    assert harness.submission == []
    assert harness.commits == 1  # durable scan checkpoint only
    assert result == {"stuck": 1, "recovered": 0, "repaired": 0}


async def test_queued_with_a_stale_submission_claim_is_cleared_and_reenqueued(monkeypatch):
    row = _row(
        GenerationStatus.QUEUED,
        metadata_json={
            "num_images": 1,
            "submission_claim": {
                "token": "crashed-worker",
                "claimed_at": (datetime.now(UTC) - timedelta(hours=2)).isoformat(),
            },
        },
    )

    result, harness = await _run(monkeypatch, [row])

    assert harness.submission == [row.id]
    assert harness.commits == 2  # claim recovery plus durable scan checkpoint
    assert row.metadata_json == {"num_images": 1}
    assert result == {"stuck": 1, "recovered": 1, "repaired": 0}


async def test_processing_with_reconciliation_required_is_left_reserved(monkeypatch):
    row = _row(
        GenerationStatus.PROCESSING,
        metadata_json={"reconciliation": {"status": "required"}},
    )

    _result, harness = await _run(monkeypatch, [row])

    assert harness.submission == []
    assert harness.refunds == []
    assert harness.commits == 1  # durable scan checkpoint only
    assert row.status == GenerationStatus.PROCESSING


@pytest.mark.parametrize("provider_status", ["COMPLETED", "ERROR", "CANCELLED"])
async def test_admin_review_reconciliation_is_not_settled_by_background_sweep(
    monkeypatch,
    provider_status,
):
    row = _row(
        GenerationStatus.PROCESSING,
        provider_request_id="fal_review_pending",
        metadata_json={
            "reconciliation": {
                "status": "required",
                "reason": "provider_submission_outcome_unknown",
            }
        },
    )

    result, harness = await _run(
        monkeypatch,
        [row],
        statuses={"fal_review_pending": SimpleNamespace(status=provider_status)},
        provider="fal",
    )

    assert harness.status_calls == []
    assert harness.finalize == []
    assert harness.refunds == []
    assert row.status == GenerationStatus.PROCESSING
    assert result == {"stuck": 1, "recovered": 0, "repaired": 0}
    assert row.error_code is None
    assert result == {"stuck": 1, "recovered": 0, "repaired": 0}


async def test_abandoned_reservation_is_refunded_and_failed(monkeypatch):
    row = _row(GenerationStatus.RESERVING_CREDITS, credits=7, user_id="user_owner")

    result, harness = await _run(monkeypatch, [row])

    assert harness.refunds == [
        (
            "user_owner",
            row.id,
            7,
            "Reconciliation refund: STUCK_NO_PROVIDER_ID",
        )
    ]
    assert row.status == GenerationStatus.REFUNDED
    assert row.error_code == "STUCK_NO_PROVIDER_ID"
    assert row.failed_at == FIXED_NOW
    assert harness.commits == 2  # financial settlement plus durable scan checkpoint
    assert result == {"stuck": 1, "recovered": 0, "repaired": 1}


async def test_a_row_already_terminal_is_not_refunded_again(monkeypatch):
    stale = _row(GenerationStatus.RESERVING_CREDITS, credits=7)
    current = _row(GenerationStatus.REFUNDED, row_id=stale.id)

    result, harness = await _run(monkeypatch, [stale], locked={stale.id: current})

    assert harness.refunds == []
    assert harness.commits == 1  # durable scan checkpoint only
    assert current.status == GenerationStatus.REFUNDED
    assert current.error_code is None
    assert result == {"stuck": 1, "recovered": 0, "repaired": 0}


async def test_a_row_deleted_between_scan_and_repair_is_a_noop(monkeypatch):
    row = _row(GenerationStatus.RESERVING_CREDITS, credits=7)

    result, harness = await _run(monkeypatch, [row], locked={})

    assert harness.locked == [row.id]
    assert harness.refunds == []
    assert harness.commits == 1  # durable scan checkpoint only
    assert result == {"stuck": 1, "recovered": 0, "repaired": 0}


async def test_non_fal_provider_never_polls_a_status_api(monkeypatch):
    row = _row(GenerationStatus.PROCESSING, provider_request_id="other_1")

    result, harness = await _run(monkeypatch, [row], provider="fake")

    assert harness.status_calls == []
    assert harness.finalize == []
    assert harness.refunds == []
    assert result == {"stuck": 1, "recovered": 0, "repaired": 0}
    assert row.status == GenerationStatus.PROCESSING


async def test_fal_completed_is_reenqueued_for_finalize(monkeypatch):
    row = _row(GenerationStatus.PROCESSING, provider_request_id="fal_done")
    statuses = {"fal_done": {"status": "COMPLETED"}}
    results = {
        "fal_done": {
            "images": [{"url": "https://fal.example/image.png", "content_type": "image/png"}]
        }
    }

    result, harness = await _run(
        monkeypatch, [row], statuses=statuses, results=results, provider="fal"
    )

    assert harness.status_calls == ["fal_done"]
    assert harness.status_applications == ["fal-model:model_sweep"]
    assert harness.result_calls == [("fal-model:model_sweep", "fal_done")]
    assert harness.finalize == [row.id]
    assert harness.refunds == []
    assert result == {"stuck": 1, "recovered": 1, "repaired": 0}
    assert row.status == GenerationStatus.POSTPROCESSING
    assert row.metadata_json["provider_output_url"] == "https://fal.example/image.png"
    assert row.metadata_json["provider_content_type"] == "image/png"


async def test_native_fal_completed_is_recovered_and_finalized(monkeypatch):
    row = _row(GenerationStatus.PROCESSING, provider_request_id="fal_native_done")
    statuses = {"fal_native_done": Completed(logs=None, metrics={"inference_time": 1.2})}
    results = {"fal_native_done": {"images": [{"url": "https://fal.example/native.png"}]}}

    result, harness = await _run(
        monkeypatch, [row], statuses=statuses, results=results, provider="fal"
    )

    assert harness.status_calls == ["fal_native_done"]
    assert harness.result_calls == [("fal-model:model_sweep", "fal_native_done")]
    assert harness.finalize == [row.id]
    assert harness.refunds == []
    assert row.status == GenerationStatus.POSTPROCESSING
    assert result == {"stuck": 1, "recovered": 1, "repaired": 0}


async def test_native_fal_completed_error_is_terminal_and_does_not_fetch_result(monkeypatch):
    row = _row(GenerationStatus.PROCESSING, provider_request_id="fal_native_failed", credits=4)
    statuses = {
        "fal_native_failed": Completed(logs=None, metrics={}, error="inference failed"),
    }

    result, harness = await _run(monkeypatch, [row], statuses=statuses, provider="fal")

    assert harness.result_calls == []
    assert harness.refunds == [
        (row.user_id, row.id, 4, "Reconciliation refund: STUCK_PROVIDER_FAILED")
    ]
    assert row.status == GenerationStatus.REFUNDED
    assert result == {"stuck": 1, "recovered": 0, "repaired": 1}


@pytest.mark.parametrize("status", [Queued(position=2), InProgress(logs=None)])
async def test_native_fal_queued_or_running_stays_held(monkeypatch, status):
    row = _row(GenerationStatus.PROCESSING, provider_request_id="fal_native_waiting")
    result, harness = await _run(
        monkeypatch,
        [row],
        statuses={"fal_native_waiting": status},
        provider="fal",
    )

    assert harness.refunds == []
    assert harness.result_calls == []
    assert row.status == GenerationStatus.PROCESSING
    assert result == {"stuck": 1, "recovered": 0, "repaired": 0}


@pytest.mark.parametrize(
    "response",
    [
        {"status": "IN_PROGRESS", "request_id": "fal-wrong-request"},
        SimpleNamespace(status="UNKNOWN"),
    ],
)
async def test_unrecognized_or_mismatched_fal_status_keeps_credits_held(monkeypatch, response):
    row = _row(GenerationStatus.PROCESSING, provider_request_id="fal_expected_request", credits=8)

    result, harness = await _run(
        monkeypatch,
        [row],
        statuses={"fal_expected_request": response},
        provider="fal",
    )

    assert harness.refunds == []
    assert harness.result_calls == []
    assert row.status == GenerationStatus.PROCESSING
    assert row.error_code is None
    assert result == {"stuck": 1, "recovered": 0, "repaired": 0}


async def test_fal_result_retrieval_failure_keeps_generation_reserved(monkeypatch):
    row = _row(GenerationStatus.PROCESSING, provider_request_id="fal_result_unavailable", credits=7)
    statuses = {"fal_result_unavailable": {"status": "COMPLETED"}}

    result, harness = await _run(
        monkeypatch,
        [row],
        statuses=statuses,
        failing_result_ids={"fal_result_unavailable"},
        provider="fal",
    )

    assert harness.finalize == []
    assert harness.refunds == []
    assert harness.result_calls == [("fal-model:model_sweep", "fal_result_unavailable")]
    assert harness.result_review_calls == []
    assert row.status == GenerationStatus.PROCESSING
    assert row.metadata_json is None
    assert result == {"stuck": 1, "recovered": 0, "repaired": 0}


async def test_fal_completed_result_is_adopted_on_later_sweep_after_temporary_lookup_failure(
    monkeypatch,
):
    row = _row(GenerationStatus.PROCESSING, provider_request_id="fal_result_retry", credits=7)
    statuses = {"fal_result_retry": Completed(logs=None, metrics={})}
    results = {"fal_result_retry": {"images": [{"url": "https://fal.example/recovered.png"}]}}
    failures = {"fal_result_retry"}
    harness = Harness()
    _install(
        monkeypatch,
        harness,
        rows=[row],
        statuses=statuses,
        results=results,
        failing_result_ids=failures,
        provider="fal",
    )

    first = await tasks.sweep_stuck_generations()
    assert row.status == GenerationStatus.PROCESSING
    assert row.metadata_json is None
    assert harness.finalize == []
    assert harness.refunds == []
    assert harness.result_review_calls == []

    # The failure was transient: the next reconciliation pass can adopt the
    # result for the same persisted provider request without resubmitting.
    failures.clear()
    second = await tasks.sweep_stuck_generations()

    assert first == {"stuck": 1, "recovered": 0, "repaired": 0}
    assert second == {"stuck": 1, "recovered": 1, "repaired": 0}
    assert harness.result_calls == [
        ("fal-model:model_sweep", "fal_result_retry"),
        ("fal-model:model_sweep", "fal_result_retry"),
    ]
    assert harness.status_calls == ["fal_result_retry", "fal_result_retry"]
    assert harness.finalize == [row.id]
    assert harness.refunds == []
    assert harness.result_review_calls == []
    assert row.status == GenerationStatus.POSTPROCESSING
    assert row.metadata_json["provider_output_url"] == "https://fal.example/recovered.png"


async def test_fal_unrecognized_result_keeps_generation_reserved(monkeypatch):
    row = _row(GenerationStatus.PROCESSING, provider_request_id="fal_bad_result", credits=7)
    statuses = {"fal_bad_result": {"status": "COMPLETED"}}
    results = {"fal_bad_result": {"unexpected": {"url": "https://fal.example/image.png"}}}

    result, harness = await _run(
        monkeypatch, [row], statuses=statuses, results=results, provider="fal"
    )

    assert harness.finalize == []
    assert harness.refunds == []
    assert harness.result_review_calls == [(row.id, "result_payload_unrecognized")]
    assert row.status == GenerationStatus.PROCESSING
    assert result == {"stuck": 1, "recovered": 0, "repaired": 0}


async def test_fal_result_with_conflicting_request_identity_is_not_adopted(monkeypatch):
    row = _row(GenerationStatus.PROCESSING, provider_request_id="fal_expected_result", credits=7)
    results = {
        "fal_expected_result": {
            "request_id": "fal_other_result",
            "images": [{"url": "https://fal.example/wrong.png"}],
        },
    }

    result, harness = await _run(
        monkeypatch,
        [row],
        statuses={"fal_expected_result": {"status": "COMPLETED"}},
        results=results,
        provider="fal",
    )

    assert harness.finalize == []
    assert harness.refunds == []
    assert harness.result_review_calls == [(row.id, "result_payload_unrecognized")]
    assert row.status == GenerationStatus.PROCESSING
    assert result == {"stuck": 1, "recovered": 0, "repaired": 0}


async def test_fal_result_recovery_does_not_overwrite_a_concurrent_callback(monkeypatch):
    scanned = _row(GenerationStatus.PROCESSING, provider_request_id="fal_callback_won")
    callback_winner = _row(
        GenerationStatus.POSTPROCESSING,
        provider_request_id="fal_callback_won",
        row_id=scanned.id,
        metadata_json={"provider_output_url": "https://fal.example/callback.png"},
    )
    statuses = {"fal_callback_won": {"status": "COMPLETED"}}
    results = {"fal_callback_won": {"images": [{"url": "https://fal.example/recovered.png"}]}}

    result, harness = await _run(
        monkeypatch,
        [scanned],
        statuses=statuses,
        results=results,
        provider="fal",
        locked={scanned.id: callback_winner},
    )

    assert harness.finalize == []
    assert harness.refunds == []
    assert harness.commits == 1  # durable scan checkpoint only
    assert callback_winner.status == GenerationStatus.POSTPROCESSING
    assert (
        callback_winner.metadata_json["provider_output_url"] == "https://fal.example/callback.png"
    )
    assert result == {"stuck": 1, "recovered": 0, "repaired": 0}


@pytest.mark.parametrize("provider_status", ["ERROR", "CANCELLED"])
async def test_fal_terminal_failure_is_refunded(monkeypatch, provider_status):
    row = _row(GenerationStatus.PROCESSING, provider_request_id="fal_failed", credits=4)
    statuses = {"fal_failed": SimpleNamespace(status=provider_status)}

    result, harness = await _run(monkeypatch, [row], statuses=statuses, provider="fal")

    assert harness.refunds == [
        (
            row.user_id,
            row.id,
            4,
            "Reconciliation refund: STUCK_PROVIDER_FAILED",
        )
    ]
    assert row.status == GenerationStatus.REFUNDED
    assert row.error_code == "STUCK_PROVIDER_FAILED"
    assert harness.commits == 2  # provider settlement plus durable scan checkpoint
    assert result == {"stuck": 1, "recovered": 0, "repaired": 1}


async def test_fal_in_progress_is_left_alone(monkeypatch):
    row = _row(GenerationStatus.PROCESSING, provider_request_id="fal_running")
    statuses = {"fal_running": SimpleNamespace(status="IN_PROGRESS")}

    result, harness = await _run(monkeypatch, [row], statuses=statuses, provider="fal")

    assert harness.status_calls == ["fal_running"]
    assert harness.status_applications == ["fal-model:model_sweep"]
    assert harness.finalize == []
    assert harness.refunds == []
    assert result == {"stuck": 1, "recovered": 0, "repaired": 0}


async def test_a_status_failure_is_skipped_without_aborting_the_pass(monkeypatch):
    broken = _row(GenerationStatus.PROCESSING, provider_request_id="fal_broken")
    completed = _row(GenerationStatus.PROCESSING, provider_request_id="fal_done")
    statuses = {"fal_done": SimpleNamespace(status="COMPLETED")}
    results = {"fal_done": {"images": [{"url": "https://fal.example/image.png"}]}}

    result, harness = await _run(
        monkeypatch,
        [broken, completed],
        statuses=statuses,
        results=results,
        failing_request_ids={"fal_broken"},
        provider="fal",
    )

    assert harness.status_calls == ["fal_broken", "fal_done"]
    assert harness.status_applications == ["fal-model:model_sweep", "fal-model:model_sweep"]
    assert harness.finalize == [completed.id]
    assert harness.refunds == []
    assert result == {"stuck": 2, "recovered": 1, "repaired": 0}
    assert broken.status == GenerationStatus.PROCESSING


async def test_the_blocking_provider_client_runs_off_the_event_loop(monkeypatch):
    row = _row(GenerationStatus.PROCESSING, provider_request_id="fal_thread")
    statuses = {"fal_thread": SimpleNamespace(status="IN_PROGRESS")}

    _result, harness = await _run(monkeypatch, [row], statuses=statuses, provider="fal")

    assert harness.status_threads, "the status API must have been polled"
    assert all(name != threading.main_thread().name for name in harness.status_threads)


async def test_cutoff_comes_from_the_configured_stuck_minutes(monkeypatch):
    _result, harness = await _run(monkeypatch, [], stuck_minutes=45)

    assert harness.cutoffs == [FIXED_NOW - timedelta(minutes=45)]


async def test_pending_fal_callback_recovery_replays_unmatched_event(monkeypatch):
    from app.scheduler import tasks as task_module

    event = SimpleNamespace(
        provider="fal",
        provider_event_id="fal-request-early",
        processed=False,
        processing_error="awaiting_generation_correlation",
        payload={"request_id": "fal-request-early", "status": "COMPLETED"},
    )

    class Result:
        def scalars(self):
            return self

        def all(self):
            return [event]

    class Session:
        commits = 0

        async def execute(self, _statement):
            return Result()

        async def commit(self):
            self.commits += 1

    @asynccontextmanager
    async def system_session():
        yield Session()

    monkeypatch.setattr(task_module, "system_session", system_session)
    replayed = []

    async def handle(_session, payload):
        replayed.append(payload)
        event.processed = True
        return {"ok": True, "queued": True}

    monkeypatch.setattr(task_module, "handle_fal_webhook", handle)

    recovered = await task_module.replay_pending_fal_callbacks()

    assert recovered == 1
    assert replayed == [event.payload]
    assert event.processed is True


async def test_expired_unsubmitted_cancellation_is_settled_by_reconciliation(monkeypatch):
    requested_at = FIXED_NOW - timedelta(minutes=61)
    row = _row(
        GenerationStatus.CANCELLATION_REQUESTED,
        metadata_json={"cancellation": {"requested_at": requested_at.isoformat()}},
    )

    result, harness = await _run(monkeypatch, [row])

    assert harness.cancellation_settlements == [
        (row.id, "reconciliation_sweep", FIXED_NOW - timedelta(minutes=60))
    ]
    assert row.status == GenerationStatus.CANCELLED
    assert row.metadata_json["cancellation"]["settled_by"] == "reconciliation_sweep"
    assert len(harness.refunds) == 1
    assert result == {"stuck": 1, "recovered": 0, "repaired": 1}


async def test_recent_cancellation_is_not_settled_by_reconciliation(monkeypatch):
    requested_at = FIXED_NOW - timedelta(minutes=59)
    row = _row(
        GenerationStatus.CANCELLATION_REQUESTED,
        metadata_json={"cancellation": {"requested_at": requested_at.isoformat()}},
    )

    result, harness = await _run(monkeypatch, [row])

    assert harness.cancellation_settlements == [
        (row.id, "reconciliation_sweep", FIXED_NOW - timedelta(minutes=60))
    ]
    assert row.status == GenerationStatus.CANCELLATION_REQUESTED
    assert harness.refunds == []
    assert result == {"stuck": 1, "recovered": 0, "repaired": 0}


@pytest.mark.parametrize("provider_cancel_status", [None, "requesting", "unknown"])
async def test_recovered_cancellation_is_automatically_readmitted(monkeypatch, provider_cancel_status):
    row = _row(
        GenerationStatus.CANCELLATION_REQUESTED, provider_request_id="current-request",
        metadata_json={
            "reconciliation": {"status": "resolved", "decision": "provider_accepted"},
            "cancellation": {
                "requested_at": (FIXED_NOW - timedelta(minutes=31)).isoformat(),
                "provider_contacted": True, "provider_request_id": "current-request",
                "provider_cancel_status": provider_cancel_status,
            },
        },
    )
    dispatches = []

    async def enqueue(generation_id):
        dispatches.append(generation_id)

    monkeypatch.setattr("app.jobs.queue.enqueue_provider_cancellation", enqueue)
    result, harness = await _run(monkeypatch, [row])
    assert dispatches == ([row.id] if provider_cancel_status is None else [])
    assert row.status == GenerationStatus.CANCELLATION_REQUESTED
    assert row.provider_request_id == "current-request"
    assert harness.refunds == []
    assert result["recovered"] == (1 if provider_cancel_status is None else 0)


async def test_cancellation_recovery_enqueue_failure_does_not_starve_later_entry(monkeypatch):
    cancellation = _row(
        GenerationStatus.CANCELLATION_REQUESTED, provider_request_id="current-request",
        metadata_json={"cancellation": {"requested_at": (FIXED_NOW - timedelta(minutes=31)).isoformat()}},
    )
    finalizing = _row(GenerationStatus.POSTPROCESSING)

    async def fail_enqueue(_id):
        raise TimeoutError("contained cancellation queue failure")

    monkeypatch.setattr("app.jobs.queue.enqueue_provider_cancellation", fail_enqueue)
    result, harness = await _run(monkeypatch, [cancellation, finalizing])
    assert harness.finalize == [finalizing.id]
    assert harness.refunds == []
    assert cancellation.status == GenerationStatus.CANCELLATION_REQUESTED
    assert result["recovered"] == 1


async def test_mixed_batch_reports_recovered_and_repaired_separately(monkeypatch):
    postprocessing = _row(GenerationStatus.POSTPROCESSING, provider_request_id="fal_pp")
    queued = _row(GenerationStatus.QUEUED)
    reserving = _row(GenerationStatus.RESERVING_CREDITS, credits=3)
    completed = _row(GenerationStatus.PROCESSING, provider_request_id="fal_done")
    failed = _row(GenerationStatus.PROCESSING, provider_request_id="fal_error", credits=6)
    running = _row(GenerationStatus.PROCESSING, provider_request_id="fal_running")
    other_provider = _row(GenerationStatus.PROCESSING, provider_request_id="other_1")
    ambiguous = _row(
        GenerationStatus.PROCESSING,
        metadata_json={"reconciliation": {"status": "required"}},
    )
    statuses = {
        "fal_done": SimpleNamespace(status="COMPLETED"),
        "fal_error": SimpleNamespace(status="ERROR"),
        "fal_running": SimpleNamespace(status="IN_PROGRESS"),
    }
    results = {
        completed.provider_request_id: {
            "video": {"url": "https://fal.example/clip.mp4", "content_type": "video/mp4"}
        }
    }

    result, harness = await _run(
        monkeypatch,
        [
            postprocessing,
            queued,
            reserving,
            completed,
            failed,
            running,
            other_provider,
            ambiguous,
        ],
        statuses=statuses,
        results=results,
        provider="fal",
    )

    assert harness.finalize == [postprocessing.id, completed.id]
    assert harness.result_calls == [("fal-model:model_sweep", completed.provider_request_id)]
    assert harness.submission == [queued.id]
    assert harness.refunds == [
        (
            reserving.user_id,
            reserving.id,
            3,
            "Reconciliation refund: STUCK_NO_PROVIDER_ID",
        ),
        (
            failed.user_id,
            failed.id,
            6,
            "Reconciliation refund: STUCK_PROVIDER_FAILED",
        ),
    ]
    assert result == {"stuck": 8, "recovered": 3, "repaired": 2}
    # Untouched: still in progress, ambiguous submission, non-fal provider.
    for row in (running, ambiguous, other_provider):
        assert row.status == GenerationStatus.PROCESSING
        assert row.error_code is None


async def test_shutdown_before_the_loop_starts_runs_no_sweep(monkeypatch):
    calls: list[int] = []

    async def fake_sweep() -> None:
        calls.append(1)

    monkeypatch.setattr(scheduler_module, "sweep_stuck_generations", fake_sweep)

    async def no_pending_callbacks() -> int:
        return 0

    monkeypatch.setattr(scheduler_module, "replay_pending_fal_callbacks", no_pending_callbacks)
    stop_event = asyncio.Event()
    stop_event.set()

    await scheduler_module.run_scheduler_loop(stop_event)

    assert calls == []


async def test_shutdown_during_a_sweep_does_not_start_another(monkeypatch):
    calls: list[int] = []

    async def no_dispatches() -> int:
        return 0

    async def fake_sweep() -> None:
        calls.append(1)
        stop_event.set()  # shutdown arrives while this sweep is in flight

    monkeypatch.setattr(
        scheduler_module, "recover_pending_production_task_dispatches", no_dispatches
    )
    monkeypatch.setattr(scheduler_module, "sweep_stuck_generations", fake_sweep)

    async def no_pending_callbacks() -> int:
        return 0

    monkeypatch.setattr(scheduler_module, "replay_pending_fal_callbacks", no_pending_callbacks)

    async def no_settlements() -> int:
        return 0

    monkeypatch.setattr(scheduler_module, "process_due_production_settlements", no_settlements)
    stop_event = asyncio.Event()

    await asyncio.wait_for(scheduler_module.run_scheduler_loop(stop_event), timeout=2)

    assert calls == [1]


async def test_dispatch_recovery_error_does_not_skip_other_schedulers(monkeypatch):
    calls: list[str] = []
    stop_event = asyncio.Event()

    async def failed_dispatch_recovery() -> int:
        raise RuntimeError("isolated queue unavailable")

    async def fake_sweep() -> None:
        calls.append("generation")
        stop_event.set()

    async def no_pending_callbacks() -> int:
        return 0

    async def no_settlements() -> int:
        return 0

    monkeypatch.setattr(
        scheduler_module, "recover_pending_production_task_dispatches", failed_dispatch_recovery
    )
    monkeypatch.setattr(scheduler_module, "sweep_stuck_generations", fake_sweep)
    monkeypatch.setattr(scheduler_module, "replay_pending_fal_callbacks", no_pending_callbacks)
    monkeypatch.setattr(scheduler_module, "process_due_production_settlements", no_settlements)

    await asyncio.wait_for(scheduler_module.run_scheduler_loop(stop_event), timeout=2)

    assert calls == ["generation"]
