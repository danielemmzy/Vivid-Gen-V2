"""Framework Dubbing validation is a definitive refusal before admission."""
from unittest.mock import AsyncMock

from httpx import ASGITransport, AsyncClient

from app.dependencies import current_user_id, db_session, require_verified_email
from app.main import app


async def test_invalid_dubbing_body_never_calls_generation_admission(monkeypatch):
    admission = AsyncMock()
    monkeypatch.setattr("app.routers.workflows.GenerationService.create", admission)

    async def verified():
        return None

    async def owner():
        return "synthetic-dubbing-owner"

    async def session():
        yield None

    overrides = {require_verified_email: verified, current_user_id: owner, db_session: session}
    previous = dict(app.dependency_overrides)
    app.dependency_overrides.update(overrides)
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.post("/api/v1/workflows/dubbing", headers={"Idempotency-Key": "refused-action"},
                json={"source_video_s3_key": "uploads/synthetic/source.mp4", "target_language": "over-maximum-language-length"})
        assert response.status_code == 422
        assert isinstance(response.json()["detail"], list)
        admission.assert_not_awaited()
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous)
