"""The reconciliation sweep — the production safety net that did not exist
anywhere in the original codebase. If a fal.ai webhook is ever dropped
(network blip, our endpoint briefly down during a deploy, fal-side retry
exhaustion) or a worker crashes mid-finalize, a generation can get stuck
with its credits reserved and no way for the user to know. This task
finds anything stuck past `stuck_generation_minutes` and repairs it.

Two distinct stuck cases, handled differently — this split was added
after designing tests/integration/test_worker_crash_reconciliation.py
(chaos Test 5) and finding the original single-path version couldn't
actually recover the most common crash scenario:

  * status == POSTPROCESSING: the webhook already told us the provider
    finished (the output URL is sitting in metadata_json) — a stuck row
    here means the finalize *worker* crashed or the process restarted
    before the job ran to completion, not that the provider is slow.
    Recovery is just re-enqueueing the finalize job; provider-agnostic,
    works identically under `fal` or `fake`. This used to be entirely
    unreachable when GENERATION_PROVIDER != "fal" — the whole sweep
    short-circuited to a no-op in fake/dev mode, which meant the exact
    scenario Test 5 exists to validate couldn't be exercised without
    real fal.ai spend. Fixed.

  * status in (QUEUED, PROCESSING): no completion signal has arrived yet.
    Under `fal`, poll the provider's own status API. Under `fake`, there
    is no such API — and the fake provider's self-completion is an
    in-memory `asyncio.create_task`, which does NOT survive an API
    process restart. A generation stuck here has no proof of provider
    rejection, so it remains reserved and is marked for reconciliation.
"""

import asyncio
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import fal_client
from sqlalchemy import and_, exists, or_, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.core.config import settings
from app.core.constants import GenerationStatus
from app.core.database import system_session
from app.core.logging import get_logger
from app.jobs.queue import enqueue_generation_finalize, enqueue_generation_submission
from app.models.admin_review import AdminReviewCase, AdminReviewEvent
from app.models.webhook_event import WebhookEvent
from app.models.scheduler_checkpoint import SchedulerCheckpoint
from app.models.generation import Generation
from app.repository.ai_models import AIModelRepository
from app.repository.generations import STUCK_GENERATION_PAGE_LIMIT, GenerationRepository
from app.models.production_task import ProductionTask
from app.models.project import Shot
from app.services.generation.service import GenerationService
from app.services.providers.fal.status import normalize_fal_status
from app.services.generation.submission_claim import (
    SUBMISSION_CLAIM_KEY,
    claim_is_active,
    claim_lease_seconds,
    release_submission_claim,
)
from app.webhooks.fal import extract_provider_media_output, handle_fal_webhook

logger = get_logger(__name__)
_STUCK_GENERATION_CHECKPOINT_KEY = "stuck-generation-scan:v1"
_GENERATION_PROGRESSION_CHECKPOINT_KEY = "generation-progression-scan:v1"


async def _locked_checkpoint(session, key: str) -> SchedulerCheckpoint | None:
    """Lock this scheduler's singleton checkpoint row, creating it safely.

    `SELECT ... FOR UPDATE` cannot lock a row that does not exist yet: two
    concurrent sweeps both observed the checkpoint absent and both inserted the
    same primary key, so one of them died with a unique violation. Create the
    singleton with an insert-or-ignore first, then take the row lock so the
    caller reads and advances exactly one authoritative cursor.
    """
    await session.execute(
        pg_insert(SchedulerCheckpoint)
        .values(checkpoint_key=key)
        .on_conflict_do_nothing(index_elements=[SchedulerCheckpoint.checkpoint_key])
    )
    return (
        await session.execute(
            select(SchedulerCheckpoint)
            .where(SchedulerCheckpoint.checkpoint_key == key)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()


async def _load_stuck_generation_cursor(session):
    checkpoint = await session.get(SchedulerCheckpoint, _STUCK_GENERATION_CHECKPOINT_KEY)
    if not checkpoint or checkpoint.cursor_created_at is None or checkpoint.cursor_id is None:
        return None
    return checkpoint.cursor_created_at, checkpoint.cursor_id


async def _save_stuck_generation_cursor(session, row) -> None:
    checkpoint = await _locked_checkpoint(session, _STUCK_GENERATION_CHECKPOINT_KEY)
    if checkpoint is None:
        raise RuntimeError("The stuck-generation checkpoint could not be locked")
    checkpoint.cursor_created_at = row.created_at
    checkpoint.cursor_id = row.id


async def _clear_stuck_generation_cursor(session) -> None:
    """Drop the cursor once a sweep has seen the whole remaining backlog."""
    checkpoint = await _locked_checkpoint(session, _STUCK_GENERATION_CHECKPOINT_KEY)
    if checkpoint is not None:
        checkpoint.cursor_created_at = None
        checkpoint.cursor_id = None


async def _recover_completed_generation_progressions(session) -> int:
    """Replay terminal generation -> shot/DAG handoffs committed as pending.

    The terminal financial state and this durable intent are committed by the
    generation worker together. A separate checkpoint lets a repeatedly
    failing row be retried after the rest of a large backlog has been visited.
    """
    checkpoint = await session.get(
        SchedulerCheckpoint,
        _GENERATION_PROGRESSION_CHECKPOINT_KEY,
    )
    cursor = None
    if checkpoint and checkpoint.cursor_created_at is not None and checkpoint.cursor_id:
        cursor = (checkpoint.cursor_created_at, checkpoint.cursor_id)

    def statement(after=None):
        expected_scene_status = or_(
            and_(Generation.status == "completed", ProductionTask.status != "completed"),
            and_(
                Generation.status != "completed",
                ~ProductionTask.status.in_(("completed", "failed", "skipped")),
            ),
        )
        incomplete_scene_task = exists(
            select(ProductionTask.id).where(
                ProductionTask.shot_id == Generation.shot_id,
                ProductionTask.type == "scene",
                expected_scene_status,
            )
        )
        expected_shot_status = or_(
            and_(Generation.status == "completed", Shot.status != "completed"),
            and_(Generation.status != "completed", Shot.status.notin_(("completed", "failed"))),
        )
        incomplete_shot = exists(
            select(Shot.id).where(
                Shot.id == Generation.shot_id,
                expected_shot_status,
            )
        )
        legacy_unfinished_handoff = and_(
            Generation.shot_id.is_not(None),
            Generation.project_id.is_not(None),
            Generation.metadata_json["production_progression"]["status"].as_string().is_(None),
            or_(incomplete_scene_task, incomplete_shot),
        )
        stmt = (
            select(Generation)
            .where(
                Generation.status.in_(("completed", "refunded", "failed")),
                or_(
                    Generation.metadata_json["production_progression"]["status"].as_string()
                    == "pending",
                    legacy_unfinished_handoff,
                ),
            )
            .order_by(Generation.created_at, Generation.id)
            .limit(200)
        )
        if after is not None:
            created_at, generation_id = after
            stmt = stmt.where(
                or_(
                    Generation.created_at > created_at,
                    and_(Generation.created_at == created_at, Generation.id > generation_id),
                )
            )
        return stmt

    rows = list((await session.execute(statement(cursor))).scalars().all())
    if not rows and cursor is not None:
        rows = list((await session.execute(statement())).scalars().all())
    if not rows:
        return 0

    recovered = 0
    for row in rows:
        try:
            from app.jobs.generation import _advance_production_after_generation

            await _advance_production_after_generation(session, row.id)
            recovered += 1
        except Exception as exc:  # noqa: BLE001 - a handoff failure must not block other projects
            await session.rollback()
            await session.execute(text("SELECT set_config('app.is_system_context', 'true', true)"))
            logger.warning(
                "generation_progression_recovery_failed",
                generation_id=row.id,
                error_type=type(exc).__name__,
            )

    checkpoint = await _locked_checkpoint(session, _GENERATION_PROGRESSION_CHECKPOINT_KEY)
    if checkpoint is None:
        raise RuntimeError("The generation-progression checkpoint could not be locked")
    checkpoint.cursor_created_at = rows[-1].created_at
    checkpoint.cursor_id = rows[-1].id
    await session.commit()
    return recovered


async def recover_completed_generation_progressions() -> int:
    """Recover pending Director DAG progression after terminal generation commits."""
    async with system_session() as session:
        return await _recover_completed_generation_progressions(session)


async def _queue_unresolved_cancellation_review(generation_id: str, *, force: bool = False) -> bool:
    """Persist the 30-minute cancellation review under the generation lock."""
    async with system_session() as session:
        row = await GenerationRepository(session).get_for_update(generation_id)
        if not row or row.status != GenerationStatus.CANCELLATION_REQUESTED:
            return False
        cancellation = dict((row.metadata_json or {}).get("cancellation") or {})
        if cancellation.get("status") == "under_review" and not force:
            return False
        try:
            requested_at = datetime.fromisoformat(cancellation.get("requested_at"))
        except (TypeError, ValueError):
            if not force:
                return False
            requested_at = None
        if requested_at is not None and requested_at.tzinfo is None:
            requested_at = requested_at.replace(tzinfo=timezone.utc)
        now = datetime.now(timezone.utc)
        if not force and now - requested_at < timedelta(
            minutes=max(30, settings.unresolved_cancellation_review_minutes)
        ):
            return False

        case = (
            await session.execute(
                select(AdminReviewCase)
                .where(
                    AdminReviewCase.generation_id == generation_id,
                )
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()
        reopened = False
        if case and case.status in {"resolved", "closed"}:
            if not force:
                return False
            case.status = "open"
            case.accepted_by = case.accepted_at = case.initial_action = None
            case.decision = case.decision_reason = case.resolved_by = case.resolved_at = None
            reopened = True
        elif case and cancellation.get("status") == "under_review":
            return False
        if case is None:
            case = AdminReviewCase(
                id="review_" + uuid4().hex,
                generation_id=row.id,
                user_id=row.user_id,
                provider=((row.metadata_json or {}).get("model_snapshot") or {}).get("provider"),
                status="open",
                reason="cancellation_unresolved",
                evidence_json={},
            )
            session.add(case)
            await session.flush()
            session.add(
                AdminReviewEvent(
                    id="revent_" + uuid4().hex,
                    case_id=case.id,
                    actor_id="system",
                    actor_role="system",
                    action="cancellation_review_queued",
                    details_json={
                        "requested_at": requested_at.isoformat() if requested_at else None,
                        "provider_request_id_present": bool(row.provider_request_id),
                        "credits_held": max(
                            0, int(row.credits_reserved) - int(row.credits_charged)
                        ),
                    },
                )
            )
        elif case.status not in {"resolved", "closed"}:
            case.reason = "cancellation_unresolved"
            case.evidence_json = {
                **(case.evidence_json or {}),
                "cancellation": {
                    "requested_at": requested_at.isoformat() if requested_at else None,
                    "provider_request_id_present": bool(row.provider_request_id),
                    "credits_held": max(0, int(row.credits_reserved) - int(row.credits_charged)),
                },
            }
            session.add(
                AdminReviewEvent(
                    id="revent_" + uuid4().hex,
                    case_id=case.id,
                    actor_id="system",
                    actor_role="system",
                    action="cancellation_review_reopened" if reopened else "cancellation_review_evidence_added",
                    details_json={"status": "unresolved_after_threshold"},
                )
            )

        row.metadata_json = {
            **(row.metadata_json or {}),
            "cancellation": {
                **cancellation,
                "status": "under_review",
                "under_review_at": now.isoformat(),
                "admin_review_case_id": case.id,
            },
        }
        await session.commit()
        return True


async def _queue_provider_result_review(
    session,
    generation_id: str,
    provider_model_id: str,
    provider_request_id: str,
    issue: str,
) -> bool:
    """Persist review when completed Fal work has no usable result body."""
    row = await GenerationRepository(session).get_for_update(generation_id)
    if (
        not row
        or row.provider_request_id != provider_request_id
        or row.status not in (GenerationStatus.PROCESSING, GenerationStatus.CANCELLATION_REQUESTED)
    ):
        return False

    reconciliation = (row.metadata_json or {}).get("reconciliation") or {}
    if (
        reconciliation.get("status") == "required"
        and reconciliation.get("reason") == "provider_result_unavailable"
    ):
        return False

    detected_at = datetime.now(timezone.utc)
    held = max(0, int(row.credits_reserved) - int(row.credits_charged))
    row.metadata_json = {
        **(row.metadata_json or {}),
        "reconciliation": {
            **reconciliation,
            "status": "required",
            "reason": "provider_result_unavailable",
            "result_issue": issue,
            "detected_at": detected_at.isoformat(),
            "provider_request_id": provider_request_id,
            "credits_held": held,
        },
    }
    row.error_code = "PROVIDER_RESULT_UNAVAILABLE"

    case = (
        await session.execute(
            select(AdminReviewCase)
            .where(AdminReviewCase.generation_id == row.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    action = "case_opened"
    if case is None:
        case = AdminReviewCase(
            id="review_" + uuid4().hex,
            generation_id=row.id,
            user_id=row.user_id,
            provider="fal",
            status="open",
            reason="provider_result_unavailable",
            evidence_json={},
        )
        session.add(case)
    elif case.status == "resolved":
        # No ledger settlement occurred; retain the old decision in its event
        # history while reopening the unresolved output-delivery case.
        case.status = "open"
        case.accepted_by = None
        case.accepted_at = None
        case.initial_action = None
        case.decision = None
        case.decision_reason = None
        case.resolved_by = None
        case.resolved_at = None
        action = "case_reopened"
    else:
        action = "provider_result_recovery_failed"
    case.provider = "fal"
    case.reason = "provider_result_unavailable"
    case.evidence_json = {
        **(case.evidence_json or {}),
        "provider_request_id": provider_request_id,
        "model_id": row.model_id,
        "provider_model_id": provider_model_id,
        "result_recovery_issue": issue,
        "credits_held": held,
        "detected_at": detected_at.isoformat(),
    }
    session.add(
        AdminReviewEvent(
            id="revent_" + uuid4().hex,
            case_id=case.id,
            actor_id="system:fal_result_reconciliation",
            actor_role="system",
            action=action,
            details_json={
                "generation_id": row.id,
                "provider_request_id": provider_request_id,
                "issue": issue,
            },
        )
    )
    await session.commit()
    return True


async def _queue_financial_settlement_review(generation_id: str, error_type: str) -> None:
    """Record refusal only after its financial transaction has rolled back."""
    async with system_session() as session:
        row = await GenerationRepository(session).get_for_update(generation_id)
        if not row or GenerationStatus(row.status).is_terminal:
            return
        previous = (row.metadata_json or {}).get("reconciliation") or {}
        if previous.get("status") == "required" and previous.get("reason") == "financial_settlement_refused":
            return
        details = {
            "reason": "financial_settlement_refused", "error_type": error_type,
            "detected_at": datetime.now(timezone.utc).isoformat(),
        }
        row.metadata_json = {
            **(row.metadata_json or {}),
            "reconciliation": {**previous, **details, "status": "required"},
        }
        case = (await session.execute(select(AdminReviewCase).where(
            AdminReviewCase.generation_id == generation_id,
        ).with_for_update().execution_options(populate_existing=True))).scalar_one_or_none()
        if case is None:
            case = AdminReviewCase(
                id="review_" + uuid4().hex, generation_id=row.id, user_id=row.user_id,
                provider=((row.metadata_json or {}).get("model_snapshot") or {}).get("provider"),
                status="open", reason="financial_settlement_refused", evidence_json={},
            )
            session.add(case)
        elif case.status in {"resolved", "closed"}:
            case.status = "open"
            case.accepted_by = case.accepted_at = case.initial_action = None
            case.decision = case.decision_reason = case.resolved_by = case.resolved_at = None
        case.reason = "financial_settlement_refused"
        case.evidence_json = {**(case.evidence_json or {}), "financial_refusal": details}
        await session.flush()
        session.add(AdminReviewEvent(
            id="revent_" + uuid4().hex, case_id=case.id,
            actor_id="system", actor_role="system", action="financial_settlement_refused",
            details_json=details,
        ))
        await session.commit()


async def _settle_stuck_generation(
    generation_id: str, *, cancellation_before: datetime | None = None, **conditions,
) -> tuple[bool, bool]:
    """Attempt one record's settlement. Returns (settled, disposition_recorded).

    A refused financial settlement rolls back only its own transaction. The
    unresolved disposition is attempted in a second, separately isolated
    transaction so a review-persistence failure cannot abort the page either;
    the caller keeps the cursor before such a record so it stays eligible.
    """
    # A separate session isolates rollback from every ORM row in the scan page.
    # The settlement service still re-locks/revalidates all financial authority.
    async with system_session() as session:
        try:
            service = GenerationService(session)
            if cancellation_before is not None:
                row = await GenerationRepository(session).get_for_update(generation_id)
                if row is None:
                    return False, True
                settled = await service._settle_unsubmitted_cancellation(
                    row, settled_by="reconciliation_sweep", requested_before=cancellation_before,
                )
            else:
                settled = await service.settle_reconciliation_failure(generation_id, **conditions)
            if settled and cancellation_before is None:
                await session.commit()
            return settled, True
        except Exception as exc:  # noqa: BLE001 - preserve authority and continue the bounded page
            await session.rollback()
            error_type = type(exc).__name__
    disposition_recorded = False
    try:
        await _queue_financial_settlement_review(generation_id, error_type)
        disposition_recorded = True
    except Exception as exc:  # noqa: BLE001 - never let review persistence starve later records
        logger.warning(
            "reconciliation_financial_refusal_review_failed",
            generation_id=generation_id,
            error_type=type(exc).__name__,
        )
    logger.warning("reconciliation_financial_settlement_refused", generation_id=generation_id, error_type=error_type)
    return False, disposition_recorded


async def sweep_stuck_generations() -> dict[str, int]:
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=settings.stuck_generation_minutes)
    recovered = repaired = 0

    progression_recovered = await recover_completed_generation_progressions()
    cursor_blocker: int | None = None

    async with system_session() as session:
        cursor = await _load_stuck_generation_cursor(session)
        repo = GenerationRepository(session)
        stuck = await repo.list_stuck(cutoff, cursor=cursor)

        for index, row in enumerate(stuck):
            if row.status == GenerationStatus.CANCELLATION_REQUESTED:
                cancellation = (row.metadata_json or {}).get("cancellation") or {}
                reconciliation = (row.metadata_json or {}).get("reconciliation") or {}
                if (
                    row.provider_request_id
                    and reconciliation.get("status") != "required"
                    and cancellation.get("provider_cancel_status") not in {"accepted", "rejected", "unsupported", "requesting", "unknown"}
                ):
                    # The persisted cancellation is the outbox intent. Admin
                    # resolution may commit before Redis admission; replay the
                    # same stable job without reopening the resolved case.
                    from app.jobs.queue import enqueue_provider_cancellation

                    try:
                        await enqueue_provider_cancellation(row.id)
                        recovered += 1
                    except Exception as exc:  # noqa: BLE001 - next scan retries the persisted intent
                        logger.warning(
                            "reconciliation_cancellation_enqueue_failed",
                            generation_id=row.id, error_type=type(exc).__name__,
                        )
                await _queue_unresolved_cancellation_review(
                    row.id, force=cancellation.get("provider_cancel_status") in {"requesting", "unknown"},
                )
                expiry_minutes = max(
                    60,
                    int(settings.unsubmitted_cancellation_expiry_minutes),
                    (claim_lease_seconds() + 59) // 60,
                )
                requested_before = datetime.now(timezone.utc) - timedelta(minutes=expiry_minutes)
                settled, disposition_recorded = await _settle_stuck_generation(
                    row.id, cancellation_before=requested_before,
                )
                if settled:
                    repaired += 1
                if not disposition_recorded and cursor_blocker is None:
                    cursor_blocker = index
                continue

            if row.status == GenerationStatus.POSTPROCESSING:
                try:
                    await enqueue_generation_finalize(row.id)
                    recovered += 1
                    logger.info("reconciliation_reenqueued_finalize", generation_id=row.id)
                except Exception as exc:  # noqa: BLE001 - one queue failure must not starve the rest of the page
                    logger.warning(
                        "reconciliation_finalize_enqueue_failed",
                        generation_id=row.id,
                        error_type=type(exc).__name__,
                    )
                continue

            if (
                row.status in (GenerationStatus.PROCESSING, GenerationStatus.RESERVING_CREDITS)
                and (row.metadata_json or {}).get("reconciliation", {}).get("status") == "required"
            ):
                # The external outcome is ambiguous and an admin review case
                # owns its resolution. A status poll alone cannot supply a
                # durable output URL or authorize a refund.
                logger.warning(
                    "reconciliation_required_admin_review",
                    generation_id=row.id,
                )
                continue

            if not row.provider_request_id:
                # A QUEUED generation may have survived an API crash between
                # the DB commit and Redis enqueue. Re-enqueue it instead of
                # refunding: ARQ is the durable hand-off, and this sweep is
                # the second line of defense.
                if row.status == GenerationStatus.QUEUED:
                    if claim_is_active(row.metadata_json):
                        # A worker holds a live submission claim; do not hand
                        # the same generation to a second worker.
                        logger.info("reconciliation_submission_claim_active", generation_id=row.id)
                        continue
                    generation_id = row.id
                    if (row.metadata_json or {}).get(SUBMISSION_CLAIM_KEY):
                        # The worker that wrote this claim exceeded its lease
                        # (normally job_timeout + margin); clear it before the
                        # retry so the new worker can claim the row.
                        row.metadata_json = release_submission_claim(row.metadata_json)
                        await session.commit()
                        logger.info(
                            "reconciliation_cleared_stale_submission_claim",
                            generation_id=generation_id,
                        )
                    try:
                        await enqueue_generation_submission(generation_id)
                        recovered += 1
                        logger.info(
                            "reconciliation_reenqueued_submission", generation_id=generation_id
                        )
                    except Exception as exc:  # noqa: BLE001 - stable job identity makes the retry safe
                        logger.warning(
                            "reconciliation_submission_enqueue_failed",
                            generation_id=generation_id,
                            error_type=type(exc).__name__,
                        )
                    continue
                if (
                    row.status == GenerationStatus.PROCESSING
                    and (row.metadata_json or {}).get("reconciliation", {}).get("status")
                    == "required"
                ):
                    # A submission response may be ambiguous. Do not refund
                    # or resubmit without provider evidence; leave it for the
                    # operator/provider reconciliation workflow.
                    logger.warning(
                        "reconciliation_required_unknown_submission", generation_id=row.id
                    )
                    continue
                # RESERVING_CREDITS without a provider id is a genuinely
                # abandoned reservation.
                settled, disposition_recorded = await _settle_stuck_generation(
                    row.id, error_code="STUCK_NO_PROVIDER_ID",
                    expected_status=GenerationStatus.RESERVING_CREDITS,
                )
                if settled:
                    repaired += 1
                if not disposition_recorded and cursor_blocker is None:
                    cursor_blocker = index
                continue

            if settings.generation_provider != "fal":
                logger.warning(
                    "reconciliation_required_provider_status_unavailable", generation_id=row.id
                )
                continue

            model = await AIModelRepository(session).get(row.model_id)
            if not model or model.provider != "fal":
                logger.warning("reconciliation_provider_model_unavailable", generation_id=row.id)
                continue

            try:
                # fal_client is synchronous (requests-based). Calling it
                # directly here froze the API process's event loop for the
                # duration of every provider round trip; the provider client
                # elsewhere already uses to_thread for the same reason.
                raw_status = await asyncio.to_thread(
                    fal_client.status,
                    model.provider_model_id,
                    row.provider_request_id,
                    with_logs=False,
                )
                status_observation = normalize_fal_status(
                    raw_status,
                    expected_request_id=row.provider_request_id,
                )
            except Exception as exc:  # noqa: BLE001 - treat an unreachable provider as unresolved this pass
                logger.warning(
                    "reconciliation_status_check_failed",
                    generation_id=row.id,
                    error_type=type(exc).__name__,
                )
                continue

            if status_observation.outcome == "completed":
                try:
                    provider_result = await asyncio.to_thread(
                        fal_client.result,
                        model.provider_model_id,
                        row.provider_request_id,
                    )
                except Exception as exc:  # noqa: BLE001 - unavailable output is not proof of failure
                    # Result lookup may fail transiently after Fal reports
                    # completion. Keep the reservation and retry on a later
                    # reconciliation sweep; this is not evidence that the
                    # output is unavailable or that the generation failed.
                    logger.warning(
                        "reconciliation_result_retrieval_failed",
                        generation_id=row.id,
                        error_type=type(exc).__name__,
                    )
                    continue

                output = extract_provider_media_output(
                    provider_result,
                    require_https=True,
                    expected_request_id=row.provider_request_id,
                )
                if not output:
                    await _queue_provider_result_review(
                        session,
                        row.id,
                        model.provider_model_id,
                        row.provider_request_id,
                        "result_payload_unrecognized",
                    )
                    logger.warning("reconciliation_result_unrecognized", generation_id=row.id)
                    continue

                current = await repo.get_for_update(row.id)
                if (
                    not current
                    or current.provider_request_id != row.provider_request_id
                    or current.status
                    not in (GenerationStatus.PROCESSING, GenerationStatus.CANCELLATION_REQUESTED)
                ):
                    continue
                metadata = {
                    **(current.metadata_json or {}),
                    "provider_output_url": output["url"],
                    "provider_content_type": output.get("content_type"),
                }
                if current.status == GenerationStatus.CANCELLATION_REQUESTED:
                    cancellation = (current.metadata_json or {}).get("cancellation")
                    if isinstance(cancellation, dict):
                        metadata["cancellation"] = {
                            **cancellation,
                            "status": "superseded_by_completion",
                            "superseded_at": datetime.now(timezone.utc).isoformat(),
                        }
                current.metadata_json = metadata
                current.status = GenerationStatus.POSTPROCESSING
                await session.commit()
                try:
                    await enqueue_generation_finalize(current.id)
                except Exception as exc:  # noqa: BLE001 - durable POSTPROCESSING state is retried next scan
                    logger.warning(
                        "reconciliation_finalize_enqueue_failed",
                        generation_id=current.id,
                        error_type=type(exc).__name__,
                    )
                recovered += 1
                logger.info("reconciliation_recovered_provider_result", generation_id=row.id)
            elif status_observation.outcome == "provider_terminal_failure":
                settled, disposition_recorded = await _settle_stuck_generation(
                    row.id,
                    error_code="STUCK_PROVIDER_FAILED",
                    expected_status=GenerationStatus.PROCESSING,
                    expected_provider_request_id=row.provider_request_id,
                    provider_outcome=status_observation.outcome,
                )
                if settled:
                    repaired += 1
                if not disposition_recorded and cursor_blocker is None:
                    cursor_blocker = index
            # else still legitimately in progress on fal's side — leave it

        if stuck:
            # Commit the page cursor only after every row has been considered.
            # An interruption replays the page; all recovery actions are
            # idempotent, and no unvisited suffix is skipped. A record whose
            # unresolved disposition could not be durably recorded keeps the
            # cursor before it so it stays eligible for a later sweep.
            #
            # A page shorter than the scan limit is the end of the backlog, so
            # the cursor is cleared (the next sweep starts from the beginning).
            # Keeping it would make `created_at = cursor AND id < cursor_id`
            # unreachable until an empty page happened to wrap: a row written
            # at the same instant as the cursor row would silently never be
            # reconciled, which is a skipped stuck generation, not fairness.
            if cursor_blocker is None:
                if len(stuck) < STUCK_GENERATION_PAGE_LIMIT:
                    await _clear_stuck_generation_cursor(session)
                else:
                    await _save_stuck_generation_cursor(session, stuck[-1])
            elif cursor_blocker > 0:
                await _save_stuck_generation_cursor(session, stuck[cursor_blocker - 1])
            await session.commit()

    logger.info(
        "reconciliation_sweep_complete",
        stuck=len(stuck),
        recovered=recovered,
        repaired=repaired,
        production_progressions_recovered=progression_recovered,
    )
    return {"stuck": len(stuck), "recovered": recovered, "repaired": repaired}


async def replay_pending_fal_callbacks() -> int:
    """Recover callbacks persisted before their generation's provider ID.

    This closes the crash window after the provider ID commit but before the
    submitting worker can replay the event. Unmatched records remain pending
    and are reconsidered by a later scheduler iteration.
    """
    async with system_session() as session:
        events = (
            (
                await session.execute(
                    select(WebhookEvent)
                    .where(
                        WebhookEvent.provider == "fal",
                        WebhookEvent.processed.is_(False),
                        WebhookEvent.processing_error == "awaiting_generation_correlation",
                    )
                    .order_by(WebhookEvent.received_at)
                    .limit(100)
                )
            )
            .scalars()
            .all()
        )
        replayed = 0
        for event in events:
            result = await handle_fal_webhook(session, event.payload)
            if result.get("queued") or result.get("cancelled") or event.processed:
                replayed += 1
        if replayed:
            logger.info("pending_fal_callbacks_replayed", count=replayed)
        return replayed
