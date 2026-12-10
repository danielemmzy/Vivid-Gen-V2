"""Trusted Fal status observation tests; provider calls are inert fakes."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import settings
from app.core.exceptions import InvalidGenerationParamsError
from app.core.security import InternalPrincipal
from app.models.admin_review import AdminReviewCase
from app.models.generation import Generation
from app.routers.admin import (
    ResolveReviewRequest,
    observe_review_case_provider_status,
    resolve_review_case,
)

from .conftest import new_id

pytestmark = pytest.mark.integration


def _factory(engine):
    return async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


async def _seed_uncertain_case(engine, as_system, *, provider="fal", request_id="fal_req_1"):
    user_id = new_id("user")
    generation_id = new_id("gen")
    case_id = new_id("review")
    request_id = f"{request_id}_{generation_id}"
    async with _factory(engine)() as session:
        await as_system(session)
        await session.execute(
            text(
                'INSERT INTO auth."user" (id, name, email, "updatedAt", credits) '
                "VALUES (:id, :id, :email, now(), 90)"
            ),
            {"id": user_id, "email": f"{user_id}@test.local"},
        )
        await session.execute(
            text(
                "INSERT INTO core.ai_model "
                "(id, provider, provider_model_id, name, generation_type, pricing_unit, provider_price_usd) "
                "VALUES ('flux-2', :provider, 'fal-ai/flux-2', 'Flux', 'text_to_image', 'image', 0.01) "
                "ON CONFLICT (id) DO UPDATE SET provider = EXCLUDED.provider"
            ),
            {"provider": provider},
        )
        metadata = {"reconciliation": {"status": "required", "provider_request_id": request_id}}
        await session.execute(
            text(
                "INSERT INTO core.generation "
                "(id, user_id, type, status, model_id, provider_request_id, credits_reserved, "
                "credits_charged, estimated_provider_cost_usd, metadata_json) "
                "VALUES (:gid, :uid, 'text_to_image', 'processing', 'flux-2', :request_id, 10, 0, 0.01, "
                "CAST(:metadata AS json))"
            ),
            {
                "gid": generation_id,
                "uid": user_id,
                "request_id": request_id,
                "metadata": json.dumps(metadata),
            },
        )
        await session.execute(
            text(
                "INSERT INTO core.admin_review_case "
                "(id, generation_id, user_id, provider, status, reason, evidence_json) "
                "VALUES (:cid, :gid, :uid, :provider, 'open', 'provider_submission_outcome_unknown', "
                "CAST(:evidence AS json))"
            ),
            {
                "cid": case_id,
                "gid": generation_id,
                "uid": user_id,
                "provider": provider,
                "evidence": json.dumps({"provider_request_id": request_id}),
            },
        )
        await session.commit()
    return case_id, generation_id, request_id


@pytest.mark.asyncio
async def test_admin_observation_persists_verified_fal_status_without_settling(
    db_engine,
    as_system,
    monkeypatch,
):
    case_id, generation_id, request_id = await _seed_uncertain_case(db_engine, as_system)
    monkeypatch.setattr(settings, "generation_provider", "fal")
    monkeypatch.setattr(settings, "fal_key", "isolated-test-key")
    observed = []

    def fake_status(application, request_id, with_logs=False):
        observed.append((application, request_id, with_logs))
        return SimpleNamespace(status="IN_PROGRESS")

    monkeypatch.setattr("app.routers.admin.fal_client.status", fake_status, raising=False)
    principal = InternalPrincipal(user_id="admin_test", role="admin")

    async with _factory(db_engine)() as session:
        await as_system(session)
        result = await observe_review_case_provider_status(case_id, principal, session)
        case = await session.get(AdminReviewCase, case_id)
        generation = await session.get(Generation, generation_id)
        events = (
            await session.execute(
                text(
                    "SELECT action, details_json FROM core.admin_review_event WHERE case_id = :cid"
                ),
                {"cid": case_id},
            )
        ).all()

    assert observed == [("fal-ai/flux-2", request_id, False)]
    assert result["outcome"] == "processing"
    assert result["resolution_eligible"] is True
    assert case.status == "open"
    assert generation.status == "processing"
    assert case.evidence_json["verified_provider_observation"] == {
        "verification": "provider_adapter_authenticated",
        "provider": "fal",
        "provider_request_id": request_id,
        "model_id": "flux-2",
        "provider_model_id": "fal-ai/flux-2",
        "outcome": "processing",
        "source": "fal_client.status",
    }
    assert len(events) == 1 and events[0][0] == "provider_status_observed"


@pytest.mark.asyncio
async def test_provider_terminal_failure_observation_does_not_authorize_refund(
    db_engine,
    as_system,
    monkeypatch,
):
    case_id, generation_id, request_id = await _seed_uncertain_case(db_engine, as_system)
    monkeypatch.setattr(settings, "generation_provider", "fal")
    monkeypatch.setattr(settings, "fal_key", "isolated-test-key")
    monkeypatch.setattr(
        "app.routers.admin.fal_client.status",
        lambda *_args, **_kwargs: SimpleNamespace(
            status="COMPLETED",
            error="synthetic terminal inference failure",
            error_type="inference_error",
        ),
        raising=False,
    )
    principal = InternalPrincipal(user_id="admin_test", role="admin")

    async with _factory(db_engine)() as session:
        await as_system(session)
        result = await observe_review_case_provider_status(case_id, principal, session)
        case = await session.get(AdminReviewCase, case_id)
        generation = await session.execute(
            text(
                "SELECT status, credits_reserved, credits_charged FROM core.generation WHERE id = :gid"
            ),
            {"gid": generation_id},
        )
        generation = generation.one()
        balance = (
            await session.execute(
                text(
                    'SELECT credits FROM auth."user" WHERE id = '
                    "(SELECT user_id FROM core.generation WHERE id = :gid)"
                ),
                {"gid": generation_id},
            )
        ).scalar_one()
        with pytest.raises(InvalidGenerationParamsError):
            await resolve_review_case(
                case_id,
                ResolveReviewRequest(
                    decision="provider_not_accepted",
                    reason="Provider reported an error after accepting the request",
                    provider_request_id=request_id,
                ),
                principal,
                session,
            )

    assert result["outcome"] == "provider_terminal_failure"
    assert result["resolution_eligible"] is False
    assert case.status == "open"
    assert (
        case.evidence_json["verified_provider_observation"]["outcome"]
        == "provider_terminal_failure"
    )
    assert generation.status == "processing"
    assert generation.credits_reserved == 10
    assert generation.credits_charged == 0
    assert balance == 90


@pytest.mark.asyncio
async def test_authenticated_active_status_allows_admin_to_resolve_as_accepted(
    db_engine,
    as_system,
    monkeypatch,
):
    case_id, generation_id, request_id = await _seed_uncertain_case(db_engine, as_system)
    monkeypatch.setattr(settings, "generation_provider", "fal")
    monkeypatch.setattr(settings, "fal_key", "isolated-test-key")
    monkeypatch.setattr(
        "app.routers.admin.fal_client.status",
        lambda *_args, **_kwargs: SimpleNamespace(status="IN_QUEUE"),
        raising=False,
    )
    principal = InternalPrincipal(user_id="admin_test", role="admin")

    async with _factory(db_engine)() as session:
        await as_system(session)
        await observe_review_case_provider_status(case_id, principal, session)
        result = await resolve_review_case(
            case_id,
            ResolveReviewRequest(
                decision="provider_accepted",
                reason="Authenticated provider status confirms the request was accepted",
                provider_request_id=request_id,
            ),
            principal,
            session,
        )
        case = await session.get(AdminReviewCase, case_id)
        generation = await session.get(Generation, generation_id)
        balance = (
            await session.execute(
                text(
                    'SELECT credits FROM auth."user" WHERE id = '
                    "(SELECT user_id FROM core.generation WHERE id = :gid)"
                ),
                {"gid": generation_id},
            )
        ).scalar_one()

    assert result["decision"] == "provider_accepted"
    assert case.status == "resolved"
    assert generation.status == "processing"
    assert generation.provider_request_id == request_id
    assert (generation.metadata_json or {})["reconciliation"]["status"] == "resolved"
    assert balance == 90


@pytest.mark.asyncio
async def test_completed_fal_status_without_saved_output_cannot_close_review_case(
    db_engine, as_system, monkeypatch,
):
    case_id, generation_id, request_id = await _seed_uncertain_case(db_engine, as_system)
    monkeypatch.setattr(settings, "generation_provider", "fal")
    monkeypatch.setattr(settings, "fal_key", "isolated-test-key")
    monkeypatch.setattr(
        "app.routers.admin.fal_client.status",
        lambda *_args, **_kwargs: SimpleNamespace(status="COMPLETED"),
        raising=False,
    )
    principal = InternalPrincipal(user_id="admin_test", role="admin")

    async with _factory(db_engine)() as session:
        await as_system(session)
        observed = await observe_review_case_provider_status(case_id, principal, session)
        assert observed["resolution_eligible"] is False
        with pytest.raises(InvalidGenerationParamsError):
            await resolve_review_case(
                case_id,
                ResolveReviewRequest(
                    decision="provider_accepted",
                    reason="Completion status alone does not prove an output was saved",
                    provider_request_id=request_id,
                ),
                principal,
                session,
            )
        case = await session.get(AdminReviewCase, case_id)
        generation = await session.get(Generation, generation_id)
        balance = (await session.execute(text(
            'SELECT credits FROM auth."user" WHERE id = '
            "(SELECT user_id FROM core.generation WHERE id = :gid)"
        ), {"gid": generation_id})).scalar_one()

    assert case.status == "open"
    assert generation.status == "processing"
    assert generation.output_s3_key is None
    assert balance == 90


@pytest.mark.asyncio
async def test_authenticated_terminal_failure_can_be_refunded_once_by_admin(
    db_engine,
    as_system,
    monkeypatch,
):
    case_id, generation_id, request_id = await _seed_uncertain_case(db_engine, as_system)
    monkeypatch.setattr(settings, "generation_provider", "fal")
    monkeypatch.setattr(settings, "fal_key", "isolated-test-key")
    monkeypatch.setattr(
        "app.routers.admin.fal_client.status",
        lambda *_args, **_kwargs: SimpleNamespace(
            status="COMPLETED",
            error="synthetic terminal inference failure",
            error_type="inference_error",
        ),
        raising=False,
    )
    principal = InternalPrincipal(user_id="admin_test", role="admin")

    async with _factory(db_engine)() as session:
        await as_system(session)
        await observe_review_case_provider_status(case_id, principal, session)
        result = await resolve_review_case(
            case_id,
            ResolveReviewRequest(
                decision="provider_failed",
                reason="Fal confirms terminal failure and the user receives a full credit refund",
                provider_request_id=request_id,
            ),
            principal,
            session,
        )
        balance = (
            await session.execute(
                text(
                    'SELECT credits FROM auth."user" WHERE id = '
                    "(SELECT user_id FROM core.generation WHERE id = :gid)"
                ),
                {"gid": generation_id},
            )
        ).scalar_one()
        ledger_count = (
            await session.execute(
                text(
                    "SELECT count(*) FROM core.credit_transaction WHERE generation_id = :gid "
                    "AND type = 'GENERATION_REFUND'"
                ),
                {"gid": generation_id},
            )
        ).scalar_one()
        generation = await session.get(Generation, generation_id)
        case = await session.get(AdminReviewCase, case_id)

    assert result["decision"] == "provider_failed"
    assert case.status == "resolved"
    assert case.decision == "provider_failed"
    assert generation.status == "refunded"
    assert generation.error_code == "PROVIDER_CONFIRMED_FAILED"
    assert balance == 100
    assert ledger_count == 1

    async with _factory(db_engine)() as session:
        await as_system(session)
        with pytest.raises(InvalidGenerationParamsError):
            await resolve_review_case(
                case_id,
                ResolveReviewRequest(
                    decision="provider_failed",
                    reason="Repeated settlement request must be rejected by resolved case state",
                    provider_request_id=request_id,
                ),
                principal,
                session,
            )
        balance = (
            await session.execute(
                text(
                    'SELECT credits FROM auth."user" WHERE id = '
                    "(SELECT user_id FROM core.generation WHERE id = :gid)"
                ),
                {"gid": generation_id},
            )
        ).scalar_one()
        ledger_count = (
            await session.execute(
                text(
                    "SELECT count(*) FROM core.credit_transaction WHERE generation_id = :gid "
                    "AND type = 'GENERATION_REFUND'"
                ),
                {"gid": generation_id},
            )
        ).scalar_one()
    assert balance == 100
    assert ledger_count == 1


@pytest.mark.asyncio
async def test_mismatched_request_identity_in_provider_response_is_not_recorded(
    db_engine,
    as_system,
    monkeypatch,
):
    case_id, _, request_id = await _seed_uncertain_case(db_engine, as_system)
    monkeypatch.setattr(settings, "generation_provider", "fal")
    monkeypatch.setattr(settings, "fal_key", "isolated-test-key")
    monkeypatch.setattr(
        "app.routers.admin.fal_client.status",
        lambda *_args, **_kwargs: SimpleNamespace(
            status="IN_PROGRESS", request_id="different-request"
        ),
        raising=False,
    )
    async with _factory(db_engine)() as session:
        await as_system(session)
        with pytest.raises(InvalidGenerationParamsError):
            await observe_review_case_provider_status(
                case_id,
                InternalPrincipal(user_id="admin_test", role="admin"),
                session,
            )
        case = await session.get(AdminReviewCase, case_id)

    assert case.evidence_json["provider_request_id"] == request_id
    assert "verified_provider_observation" not in case.evidence_json


@pytest.mark.asyncio
async def test_case_changed_during_fal_lookup_is_refreshed_before_recording(
    db_engine,
    as_system,
    monkeypatch,
):
    case_id, _, _ = await _seed_uncertain_case(db_engine, as_system)
    monkeypatch.setattr(settings, "generation_provider", "fal")
    monkeypatch.setattr(settings, "fal_key", "isolated-test-key")

    async def resolve_case_while_provider_is_queried():
        async with _factory(db_engine)() as concurrent_session:
            await as_system(concurrent_session)
            await concurrent_session.execute(
                text("UPDATE core.admin_review_case SET status = 'resolved' WHERE id = :cid"),
                {"cid": case_id},
            )
            await concurrent_session.commit()

    def fake_status(*_args, **_kwargs):
        asyncio.run(resolve_case_while_provider_is_queried())
        return SimpleNamespace(status="IN_PROGRESS")

    monkeypatch.setattr("app.routers.admin.fal_client.status", fake_status, raising=False)
    async with _factory(db_engine)() as session:
        await as_system(session)
        with pytest.raises(InvalidGenerationParamsError):
            await observe_review_case_provider_status(
                case_id,
                InternalPrincipal(user_id="admin_test", role="admin"),
                session,
            )

    async with _factory(db_engine)() as session:
        await as_system(session)
        case = await session.get(AdminReviewCase, case_id)
    assert case.status == "resolved"
    assert "verified_provider_observation" not in case.evidence_json


@pytest.mark.asyncio
async def test_fal_lookup_exception_keeps_case_unchanged_and_hides_provider_error(
    db_engine,
    as_system,
    monkeypatch,
):
    case_id, _, _ = await _seed_uncertain_case(db_engine, as_system)
    monkeypatch.setattr(settings, "generation_provider", "fal")
    monkeypatch.setattr(settings, "fal_key", "isolated-test-key")

    def fail_status(*_args, **_kwargs):
        raise RuntimeError("provider-secret-response-body")

    monkeypatch.setattr("app.routers.admin.fal_client.status", fail_status, raising=False)
    async with _factory(db_engine)() as session:
        await as_system(session)
        with pytest.raises(HTTPException) as exc_info:
            await observe_review_case_provider_status(
                case_id,
                InternalPrincipal(user_id="admin_test", role="admin"),
                session,
            )
    assert exc_info.value.status_code == 503
    assert "provider-secret-response-body" not in exc_info.value.detail

    async with _factory(db_engine)() as session:
        await as_system(session)
        case = await session.get(AdminReviewCase, case_id)
        events = await session.execute(
            text("SELECT count(*) FROM core.admin_review_event WHERE case_id = :cid"),
            {"cid": case_id},
        )
    assert case.status == "open"
    assert "verified_provider_observation" not in case.evidence_json
    assert events.scalar_one() == 0


@pytest.mark.asyncio
async def test_unknown_fal_status_fails_closed_without_recording_evidence(
    db_engine,
    as_system,
    monkeypatch,
):
    case_id, _, _ = await _seed_uncertain_case(db_engine, as_system)
    monkeypatch.setattr(settings, "generation_provider", "fal")
    monkeypatch.setattr(settings, "fal_key", "isolated-test-key")
    monkeypatch.setattr(
        "app.routers.admin.fal_client.status",
        lambda *_args, **_kwargs: SimpleNamespace(status="UNRECOGNIZED"),
        raising=False,
    )

    async with _factory(db_engine)() as session:
        await as_system(session)
        with pytest.raises(InvalidGenerationParamsError):
            await observe_review_case_provider_status(
                case_id,
                InternalPrincipal(user_id="admin_test", role="admin"),
                session,
            )
        case = await session.get(AdminReviewCase, case_id)

    assert case.status == "open"
    assert "verified_provider_observation" not in case.evidence_json


@pytest.mark.asyncio
async def test_provider_request_id_mismatch_fails_closed_before_status_call(
    db_engine,
    as_system,
    monkeypatch,
):
    case_id, _generation_id, request_id = await _seed_uncertain_case(
        db_engine,
        as_system,
        request_id="fal_req_generation",
    )
    monkeypatch.setattr(settings, "generation_provider", "fal")
    monkeypatch.setattr(settings, "fal_key", "isolated-test-key")
    calls = []

    def forbidden_status(*_args, **_kwargs):
        calls.append(True)
        raise AssertionError("must not query a mismatched provider request")

    monkeypatch.setattr("app.routers.admin.fal_client.status", forbidden_status, raising=False)
    async with _factory(db_engine)() as session:
        await as_system(session)
        await session.execute(
            text(
                "UPDATE core.admin_review_case SET evidence_json = CAST(:evidence AS json) WHERE id = :cid"
            ),
            {
                "cid": case_id,
                "evidence": json.dumps({"provider_request_id": f"{request_id}_other"}),
            },
        )
        await session.commit()
        with pytest.raises(InvalidGenerationParamsError):
            await observe_review_case_provider_status(
                case_id,
                InternalPrincipal(user_id="admin_test", role="admin"),
                session,
            )
    assert calls == []


@pytest.mark.asyncio
async def test_non_fal_case_cannot_use_fal_status_observation(db_engine, as_system, monkeypatch):
    case_id, _, _ = await _seed_uncertain_case(db_engine, as_system, provider="modal")
    calls = []
    monkeypatch.setattr(settings, "generation_provider", "fal")
    monkeypatch.setattr(settings, "fal_key", "isolated-test-key")
    monkeypatch.setattr(
        "app.routers.admin.fal_client.status", lambda *_a, **_k: calls.append(True), raising=False
    )
    async with _factory(db_engine)() as session:
        await as_system(session)
        with pytest.raises(InvalidGenerationParamsError):
            await observe_review_case_provider_status(
                case_id,
                InternalPrincipal(user_id="admin_test", role="admin"),
                session,
            )
    assert calls == []
