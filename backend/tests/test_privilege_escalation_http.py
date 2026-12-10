"""Chaos-testing Test 2 — privilege escalation, full HTTP integration
version (the unit-level check already existed in test_authorization.py;
this exercises the real FastAPI app end to end, over the real ASGI
transport, hitting a real admin-only route).

No database is touched by this test: `require_role`'s dependency chain
(current_principal -> require_internal_user) is a route-level dependency
that FastAPI resolves before the route function's own `system_db_session`
parameter, so a 401 here happens before any DB connection would even be
attempted — see app/dependencies.py's docstring on dependency ordering.
"""
import hashlib
import hmac
import time

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import settings
from app.dependencies import system_db_session
from app.main import app


def _sign(uid: str, ts: str, role: str) -> str:
    return hmac.new(settings.internal_api_secret.encode(), f"{uid}:{ts}:{role}".encode(), hashlib.sha256).hexdigest()


class _EmptyScalars:
    def all(self):
        return []


class _EmptyResult:
    def scalars(self):
        return _EmptyScalars()


class _EmptySystemSession:
    async def execute(self, *_args, **_kwargs):
        return _EmptyResult()


async def _empty_system_session():
    yield _EmptySystemSession()


@pytest.mark.asyncio
async def test_forged_admin_role_header_with_original_user_signature_is_rejected():
    """The exact attack from the audit: take a legitimately-signed
    request for role='user' and change only the X-Vivid-Role header to
    'admin', keeping the original signature. Expected: 401, not 403 —
    the signature simply doesn't validate for the tampered payload, so
    the request never gets far enough to reach a role check at all."""
    user_id = "user_attacker"
    timestamp = str(int(time.time()))
    signature_for_user_role = _sign(user_id, timestamp, "user")

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get(
            "/api/v1/admin/generations/flagged",
            headers={
                "X-Vivid-User-ID": user_id,
                "X-Vivid-Timestamp": timestamp,
                "X-Vivid-Role": "admin",  # tampered — signature below was computed for "user"
                "X-Vivid-Signature": signature_for_user_role,
            },
        )
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_correctly_signed_non_admin_role_is_forbidden_not_unauthorized():
    """A genuinely, correctly signed role='user' request hitting an
    admin-only route should be turned away for lacking permission (403),
    distinct from an invalid-signature case (401) — this is what proves
    require_role is actually being enforced, not just that auth works."""
    user_id = "user_ordinary"
    timestamp = str(int(time.time()))
    signature = _sign(user_id, timestamp, "user")

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get(
            "/api/v1/admin/generations/flagged",
            headers={
                "X-Vivid-User-ID": user_id,
                "X-Vivid-Timestamp": timestamp,
                "X-Vivid-Role": "user",
                "X-Vivid-Signature": signature,
            },
        )
    assert response.status_code == 403


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/api/v1/admin/review-cases/review_test/accept", {"action": "Inspect provider attempt evidence"}),
        (
            "/api/v1/admin/review-cases/review_test/resolve",
            {"decision": "provider_not_accepted", "reason": "Provider evidence confirms no accepted request"},
        ),
        ("/api/v1/admin/review-cases/review_test/observe-provider", {}),
    ],
)
@pytest.mark.asyncio
async def test_support_cannot_accept_or_resolve_provider_review_cases(path, body):
    user_id = "user_support_investigator"
    timestamp = str(int(time.time()))
    signature = _sign(user_id, timestamp, "support")

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post(
            path,
            json=body,
            headers={
                "X-Vivid-User-ID": user_id,
                "X-Vivid-Timestamp": timestamp,
                "X-Vivid-Role": "support",
                "X-Vivid-Signature": signature,
            },
        )
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_billing_role_cannot_adjust_user_credits(monkeypatch):
    user_id = "user_billing_operator"
    timestamp = str(int(time.time()))
    signature = _sign(user_id, timestamp, "billing")

    class _AdjustmentResult:
        rowcount = 1

        def first(self):
            return (100,)

    class _AdjustmentSession:
        async def execute(self, *_args, **_kwargs):
            return _AdjustmentResult()

        def add(self, _record):
            pass

        async def commit(self):
            pass

    async def _no_rate_limit(*_args, **_kwargs):
        return None

    monkeypatch.setattr("app.dependencies.enforce_rate_limit", _no_rate_limit)
    async def _adjustment_session():
        yield _AdjustmentSession()

    app.dependency_overrides[system_db_session] = _adjustment_session

    transport = ASGITransport(app=app)
    try:
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.post(
                "/api/v1/admin/credits/adjust",
                json={"user_id": "target_user", "amount": 100, "reason": "Manual balance correction"},
                headers={
                    "X-Vivid-User-ID": user_id,
                    "X-Vivid-Timestamp": timestamp,
                    "X-Vivid-Role": "billing",
                    "X-Vivid-Signature": signature,
                },
            )
    finally:
        app.dependency_overrides.pop(system_db_session, None)
    assert response.status_code == 403


@pytest.mark.parametrize("role", ["billing", "support", "operator"])
@pytest.mark.asyncio
async def test_non_admin_cannot_submit_credit_correction(role, monkeypatch):
    user_id = f"user_{role}_financial_ops"
    timestamp = str(int(time.time()))
    signature = _sign(user_id, timestamp, role)

    async def _no_rate_limit(*_args, **_kwargs):
        return None

    monkeypatch.setattr("app.dependencies.enforce_rate_limit", _no_rate_limit)
    app.dependency_overrides[system_db_session] = _empty_system_session
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.post(
                "/api/v1/admin/credits/corrections",
                json={
                    "source_transaction_id": "txn_settled_charge",
                    "amount": 10,
                    "reason": "Reverse the duplicate settled charge",
                },
                headers={
                    "X-Vivid-User-ID": user_id,
                    "X-Vivid-Timestamp": timestamp,
                    "X-Vivid-Role": role,
                    "X-Vivid-Signature": signature,
                    "Idempotency-Key": "correction-request-1",
                },
            )
    finally:
        app.dependency_overrides.pop(system_db_session, None)
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_legacy_admin_credit_adjustment_route_fails_closed(monkeypatch):
    user_id = "user_admin_legacy_adjust"
    timestamp = str(int(time.time()))
    signature = _sign(user_id, timestamp, "admin")

    async def _no_rate_limit(*_args, **_kwargs):
        return None

    monkeypatch.setattr("app.dependencies.enforce_rate_limit", _no_rate_limit)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post(
            "/api/v1/admin/credits/adjust",
            json={"user_id": "target_user", "amount": 100, "reason": "Manual balance correction"},
            headers={
                "X-Vivid-User-ID": user_id,
                "X-Vivid-Timestamp": timestamp,
                "X-Vivid-Role": "admin",
                "X-Vivid-Signature": signature,
            },
        )
    assert response.status_code == 400
    assert "two-admin" in response.text


@pytest.mark.asyncio
async def test_correctly_signed_admin_role_is_allowed_through_the_auth_layer(monkeypatch):
    """Positive control for the two tests above: a correctly signed
    role='admin' request must be allowed through the auth/role layer.

    This module is deliberately DB/Redis-free (see module docstring), but the
    route's real dependencies would open Postgres and touch Redis after auth.
    Replace only those two infrastructure dependencies with an empty system
    session and a no-op limiter, then assert the route itself succeeds — the
    stronger form of "auth did not over-block"."""
    user_id = "user_real_admin"
    timestamp = str(int(time.time()))
    signature = _sign(user_id, timestamp, "admin")

    async def _no_rate_limit(*_args, **_kwargs):
        return None

    monkeypatch.setattr("app.dependencies.enforce_rate_limit", _no_rate_limit)
    app.dependency_overrides[system_db_session] = _empty_system_session
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.get(
                "/api/v1/admin/generations/flagged",
                headers={
                    "X-Vivid-User-ID": user_id,
                    "X-Vivid-Timestamp": timestamp,
                    "X-Vivid-Role": "admin",
                    "X-Vivid-Signature": signature,
                },
            )
    finally:
        app.dependency_overrides.pop(system_db_session, None)
    assert response.status_code == 200, response.text
