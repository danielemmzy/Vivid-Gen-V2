"""Provider-confirmed cancellation settlement (fal webhook).

These are protocol-level tests with fakes: they pin the settlement contract
(refund once, CANCELLED, terminal rows untouched) and the webhook wiring. They
do not prove PostgreSQL locking or concurrency behavior.
"""
from types import SimpleNamespace

import pytest

from app.core.constants import GenerationStatus
from app.services.generation.service import GenerationService
from app.webhooks import fal as fal_webhook


class _FakeSession:
    def __init__(self) -> None:
        self.commits = 0
        self.flushes = 0
        # Evidence returned by `_has_succeeded_attempt`'s SELECT.
        self.succeeded_attempt = None

    async def flush(self) -> None:
        self.flushes += 1

    async def commit(self) -> None:
        self.commits += 1

    async def execute(self, statement, params=None):
        return _ScalarResult(self.succeeded_attempt)


class _Rows:
    def __init__(self, row: SimpleNamespace | None) -> None:
        self.row = row

    async def get_for_update(self, generation_id: str):
        if self.row is not None and self.row.id == generation_id:
            return self.row
        return None

    async def get_by_provider_request_id_for_update(self, request_id: str):
        if self.row is not None and self.row.provider_request_id == request_id:
            return self.row
        return None


class _Credits:
    def __init__(self) -> None:
        self.refunds: list[tuple[str, str, int, str]] = []

    async def refund(self, user_id, generation_id, amount, description) -> int:
        self.refunds.append((user_id, generation_id, amount, description))
        return 0


def _row(**overrides) -> SimpleNamespace:
    row = SimpleNamespace(
        id="gen-cancel-1",
        user_id="user-cancel-1",
        status=GenerationStatus.PROCESSING,
        provider_request_id="fal-request-1",
        credits_reserved=8,
        credits_charged=0,
        metadata_json={"model_snapshot": {"id": "wan-2.2-ti2v-5b-i2v"}},
        error_code=None,
        failed_at=None,
        shot_id=None,
        production_id=None,
    )
    for key, value in overrides.items():
        setattr(row, key, value)
    return row


def _service(row, credits):
    session = _FakeSession()
    service = GenerationService(session)
    service.generations = _Rows(row)
    service.credits = credits
    return service, session


async def test_provider_confirmed_cancellation_refunds_reservation_once_and_marks_cancelled():
    row = _row()
    credits = _Credits()
    service, session = _service(row, credits)

    settled = await service.confirm_provider_cancellation(
        row.id, reason="Provider confirmed cancellation"
    )

    assert settled is True
    assert row.status == GenerationStatus.CANCELLED
    assert row.error_code == "CANCELLED_BY_PROVIDER"
    assert row.failed_at is not None
    assert row.metadata_json["cancellation"] == {
        "source": "provider",
        "reason": "Provider confirmed cancellation",
    }
    assert row.metadata_json["model_snapshot"] == {"id": "wan-2.2-ti2v-5b-i2v"}
    assert credits.refunds == [
        (row.user_id, row.id, 8, "Refund: provider confirmed cancellation")
    ]
    # The webhook handler owns the commit, so settlement alone does not commit.
    assert session.commits == 0


async def test_repeated_provider_confirmed_cancellation_does_not_refund_twice():
    row = _row()
    credits = _Credits()
    service, _ = _service(row, credits)

    first = await service.confirm_provider_cancellation(row.id, reason="first delivery")
    second = await service.confirm_provider_cancellation(row.id, reason="replayed delivery")

    assert first is True
    assert second is False
    assert row.status == GenerationStatus.CANCELLED
    assert len(credits.refunds) == 1
    # A replay must not rewrite the cancellation metadata recorded by the winner.
    assert row.metadata_json["cancellation"]["reason"] == "first delivery"


@pytest.mark.parametrize(
    "terminal_status",
    [GenerationStatus.COMPLETED, GenerationStatus.REFUNDED, GenerationStatus.CANCELLED],
)
async def test_provider_cancellation_after_terminal_state_is_a_noop(terminal_status):
    row = _row(
        status=terminal_status,
        credits_charged=8,
        metadata_json={"provider_output_url": "file:///finished-output.mp4"},
        error_code=None,
    )
    credits = _Credits()
    service, session = _service(row, credits)

    settled = await service.confirm_provider_cancellation(row.id, reason="late callback")

    assert settled is False
    assert row.status == terminal_status
    assert row.error_code is None
    assert credits.refunds == []
    assert row.metadata_json == {"provider_output_url": "file:///finished-output.mp4"}
    assert session.commits == 0


class _ScalarResult:
    def __init__(self, value) -> None:
        self.value = value

    def scalar_one_or_none(self):
        return self.value


class _WebhookSession(_FakeSession):
    """Just enough session for `handle_fal_webhook`'s two execute shapes."""

    def __init__(self) -> None:
        super().__init__()
        self.event = None

    def add(self, obj) -> None:
        self.event = obj

    async def execute(self, statement, params=None):
        if params is None:
            # Idempotency lookup: the single WebhookEvent for this request id.
            return _ScalarResult(self.event)
        # Owner-exists check (auth.user).
        return _ScalarResult(1)


async def test_fal_webhook_settles_provider_confirmed_cancellation(monkeypatch):
    row = _row()
    credits = _Credits()
    session = _WebhookSession()

    def wired_service(_session):
        # Real GenerationService/settlement method; only DB access is faked.
        service = GenerationService(_session)
        service.generations = _Rows(row)
        service.credits = credits
        return service

    monkeypatch.setattr(fal_webhook, "GenerationRepository", lambda _session: _Rows(row))
    monkeypatch.setattr(fal_webhook, "GenerationService", wired_service)

    payload = {"request_id": row.provider_request_id, "status": "CANCELLED", "payload": {}}
    first = await fal_webhook.handle_fal_webhook(session, payload)
    second = await fal_webhook.handle_fal_webhook(session, payload)

    assert first == {"ok": True, "cancelled": True}
    assert second == {"ok": True, "idempotent": True}
    assert row.status == GenerationStatus.CANCELLED
    assert row.error_code == "CANCELLED_BY_PROVIDER"
    assert len(credits.refunds) == 1
    assert session.event.processed is True


# ---------------------------------------------------------------------------
# T06: unsubmitted-cancellation settlement must prove the provider never ran.
# ---------------------------------------------------------------------------


def _cancellation_requested_row(**overrides) -> SimpleNamespace:
    row = _row(
        status=GenerationStatus.CANCELLATION_REQUESTED,
        provider_request_id=None,
        metadata_json={
            "cancellation": {
                "status": "requested",
                "source": "user",
                "provider_contacted": False,
            }
        },
    )
    for key, value in overrides.items():
        setattr(row, key, value)
    return row


async def test_settle_unsubmitted_cancellation_refunds_when_no_submission_evidence():
    row = _cancellation_requested_row()
    credits = _Credits()
    service, session = _service(row, credits)

    await service._settle_unsubmitted_cancellation(row)

    assert row.status == GenerationStatus.CANCELLED
    assert row.error_code == "CANCELLED_BY_USER"
    assert row.metadata_json["cancellation"]["status"] == "settled"
    assert row.metadata_json["cancellation"]["refunded_credits"] == 8
    assert credits.refunds == [
        (row.user_id, row.id, 8, "Cancelled by user before provider submission")
    ]
    assert session.commits == 1


async def test_settle_unsubmitted_cancellation_refuses_when_attempt_succeeded():
    # A crash after the provider accepted the call but before
    # `provider_request_id` was persisted leaves this attempt row behind; it is
    # proof the job may be running, so the reservation must stay held.
    row = _cancellation_requested_row()
    credits = _Credits()
    service, session = _service(row, credits)
    session.succeeded_attempt = "gattempt-accepted"

    await service._settle_unsubmitted_cancellation(row)

    assert row.status == GenerationStatus.CANCELLATION_REQUESTED
    assert credits.refunds == []
    assert session.commits == 0


async def test_settle_unsubmitted_cancellation_refuses_while_submission_claim_active():
    from app.services.generation.submission_claim import acquire_submission_claim

    row = _cancellation_requested_row()
    row.metadata_json = acquire_submission_claim(row.metadata_json)
    credits = _Credits()
    service, session = _service(row, credits)

    await service._settle_unsubmitted_cancellation(row)

    assert row.status == GenerationStatus.CANCELLATION_REQUESTED
    assert credits.refunds == []
    assert session.commits == 0


async def test_settle_unsubmitted_cancellation_refuses_with_provider_request_id():
    row = _cancellation_requested_row(provider_request_id="fal-request-running")
    credits = _Credits()
    service, session = _service(row, credits)

    await service._settle_unsubmitted_cancellation(row)

    assert row.status == GenerationStatus.CANCELLATION_REQUESTED
    assert credits.refunds == []
    assert session.commits == 0


async def test_expired_unsubmitted_cancellation_records_reconciliation_source():
    from datetime import UTC, datetime, timedelta

    now = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)
    row = _cancellation_requested_row(metadata_json={
        "cancellation": {
            "status": "requested", "source": "user", "provider_contacted": False,
            "requested_at": (now - timedelta(minutes=61)).isoformat(),
        }
    })
    credits = _Credits()
    service, session = _service(row, credits)

    settled = await service._settle_unsubmitted_cancellation(
        row, settled_by="reconciliation_sweep", requested_before=now - timedelta(minutes=60),
    )

    assert settled is True
    assert row.status == GenerationStatus.CANCELLED
    assert row.metadata_json["cancellation"]["settled_by"] == "reconciliation_sweep"
    assert len(credits.refunds) == 1
    assert session.commits == 1


async def test_unsubmitted_cancellation_expiry_does_not_settle_before_threshold():
    from datetime import UTC, datetime, timedelta

    now = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)
    row = _cancellation_requested_row(metadata_json={
        "cancellation": {
            "status": "requested", "source": "user", "provider_contacted": False,
            "requested_at": (now - timedelta(minutes=59)).isoformat(),
        }
    })
    credits = _Credits()
    service, session = _service(row, credits)

    settled = await service._settle_unsubmitted_cancellation(
        row, settled_by="reconciliation_sweep", requested_before=now - timedelta(minutes=60),
    )

    assert settled is False
    assert row.status == GenerationStatus.CANCELLATION_REQUESTED
    assert credits.refunds == []
    assert session.commits == 0


# ---------------------------------------------------------------------------
# T06 race: cancellation requested while the provider call is in flight.
# ---------------------------------------------------------------------------

_MODEL_ID = "wan-2.2-ti2v-5b-i2v"


class _QueuedThenCancelledRows(_Rows):
    """Row locked as QUEUED for the claim, then CANCELLATION_REQUESTED.

    Mimics the interleaving where a user's cancel request commits during the
    worker's provider call.
    """

    def __init__(self, row: SimpleNamespace) -> None:
        super().__init__(row)
        self.locks = 0

    async def get_for_update(self, generation_id: str):
        self.locks += 1
        if self.locks == 1:
            self.row.status = GenerationStatus.QUEUED
        elif self.locks == 2:
            self.row.status = GenerationStatus.CANCELLATION_REQUESTED
        return self.row if self.row.id == generation_id else None


async def test_submit_queued_persists_accepted_submission_when_cancel_races(monkeypatch):
    from app.services.generation import service as generation_service_module
    from app.services.providers.base import ProviderSubmission

    enqueued_cancellations: list[str] = []

    async def record_cancel_enqueue(generation_id: str) -> None:
        enqueued_cancellations.append(generation_id)

    monkeypatch.setattr("app.jobs.queue.enqueue_provider_cancellation", record_cancel_enqueue)

    row = SimpleNamespace(
        id="gen-midflight-1",
        user_id="user-midflight-1",
        status=GenerationStatus.QUEUED,
        provider_request_id=None,
        model_id=_MODEL_ID,
        type="text_to_video",
        duration_seconds=5,
        resolution="720p",
        aspect_ratio="16:9",
        metadata_json={
            "approval_snapshot": {
                "version": "v1",
                "approved_credits": 8,
                "approved_model_id": _MODEL_ID,
            },
            "num_images": 1,
            "cancellation": {
                "status": "requested",
                "source": "user",
                "provider_contacted": False,
            },
        },
        credits_reserved=8,
        credits_charged=0,
        prompt="a neon alley",
        input_s3_key=None,
        secondary_input_s3_key=None,
        shot_id=None,
        production_id=None,
        retry_count=0,
        attempted_model_ids=None,
        started_at=None,
        error_code=None,
        error_message=None,
        failed_at=None,
    )
    credits = _Credits()
    session = _FakeSession()
    service = GenerationService(session)
    service.generations = _QueuedThenCancelledRows(row)
    service.credits = credits

    monkeypatch.setattr(
        generation_service_module, "_pinned_model",
        lambda _row: {"id": _MODEL_ID, "provider": "fake", "provider_model_id": "x"},
    )
    monkeypatch.setattr(
        generation_service_module.pricing, "estimate_reservation",
        lambda *_args, **_kwargs: (0.05, 8),
    )

    submitted: list[str] = []

    async def fake_submit(**_kwargs):
        submitted.append("called")
        return ProviderSubmission(provider_request_id="fal-request-raced", raw={})

    async def no_attempt(**_kwargs):
        return None

    service._submit_to_provider = fake_submit
    service._record_attempt = no_attempt

    await service.submit_queued(row.id)

    assert submitted == ["called"]
    # The accepted submission must be recorded, not discarded: otherwise the
    # completion webhook can never be correlated with this generation.
    assert row.provider_request_id == "fal-request-raced"
    assert row.status == GenerationStatus.CANCELLATION_REQUESTED
    assert row.metadata_json["cancellation"]["provider_contacted"] is True
    assert row.metadata_json["cancellation"]["provider_request_id"] == "fal-request-raced"
    assert enqueued_cancellations == [row.id]
    assert "submission_claim" not in row.metadata_json
    # No refund: only the provider may settle a submitted job.
    assert credits.refunds == []
