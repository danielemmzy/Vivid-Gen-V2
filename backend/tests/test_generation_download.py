from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.core.exceptions import GenerationNotFoundError, VividGenError
from app.dependencies import current_user_id, db_session, require_verified_email
from app.main import app
from app.services.generation import service as generation_service
from app.routers import generations as generations_router
from app.schemas.generation import GenerationDownloadResponse
from app.services.generation.service import GenerationService


class FakeGenerationRepository:
    def __init__(self, row):
        self.row = row

    async def get_owned(self, generation_id: str, user_id: str):
        if self.row and self.row.id == generation_id and self.row.user_id == user_id:
            return self.row
        return None


def service_for(row) -> GenerationService:
    service = GenerationService(None)
    service.generations = FakeGenerationRepository(row)
    return service


@pytest.mark.asyncio
async def test_download_url_is_owner_scoped_and_requires_a_completed_stored_result(monkeypatch):
    row = SimpleNamespace(
        id="gen_download_1",
        user_id="user_download_1",
        type="text_to_video",
        status="completed",
        output_s3_key="generations/user_download_1/gen_download_1.mp4",
    )
    calls = []
    monkeypatch.setattr(
        generation_service,
        "presign_attachment_download",
        lambda key, filename, expires=300: calls.append((key, filename, expires))
        or "https://download.example/signed",
    )

    result = await service_for(row).get_download_url(row.id, row.user_id)

    assert result.url == "https://download.example/signed"
    assert result.expires_in == 300
    assert calls == [(row.output_s3_key, "vivid-gen_download_1.mp4", 300)]

    for unavailable in (
        SimpleNamespace(**{**row.__dict__, "status": "processing"}),
        SimpleNamespace(**{**row.__dict__, "output_s3_key": None}),
    ):
        with pytest.raises(VividGenError) as error:
            await service_for(unavailable).get_download_url(unavailable.id, unavailable.user_id)
        assert error.value.http_status == 409

    with pytest.raises(GenerationNotFoundError):
        await service_for(row).get_download_url(row.id, "another-user")


def test_attachment_presign_requests_a_private_s3_download_response(monkeypatch):
    from app.services.storage import s3

    calls = []

    def fake_sign(operation, **kwargs):
        calls.append((operation, kwargs))
        return "https://s3.example/signed-attachment"

    monkeypatch.setattr(s3._client, "generate_presigned_url", fake_sign)
    monkeypatch.setattr(
        s3,
        "settings",
        SimpleNamespace(aws_s3_bucket_name="vividgen-test"),
    )

    url = s3.presign_attachment_download(
        "generations/user_1/gen_1.mp4", "vivid-gen_1.mp4", expires=300
    )

    assert url == "https://s3.example/signed-attachment"
    assert calls == [
        (
            "get_object",
            {
                "Params": {
                    "Bucket": "vividgen-test",
                    "Key": "generations/user_1/gen_1.mp4",
                    "ResponseContentDisposition": 'attachment; filename="vivid-gen_1.mp4"',
                },
                "ExpiresIn": 300,
            },
        )
    ]


@pytest.mark.asyncio
async def test_download_route_passes_authenticated_user_to_owner_scoped_service(monkeypatch):
    from httpx import ASGITransport, AsyncClient

    calls = []

    class FakeService:
        def __init__(self, _session):
            pass

        async def get_download_url(self, generation_id, user_id):
            calls.append((generation_id, user_id))
            return GenerationDownloadResponse(
                url="https://download.example/signed", expires_in=300
            )

    async def verified():
        return None

    async def user():
        return "user_download_2"

    async def session():
        yield None

    monkeypatch.setattr(generations_router, "GenerationService", FakeService)
    app.dependency_overrides[require_verified_email] = verified
    app.dependency_overrides[current_user_id] = user
    app.dependency_overrides[db_session] = session
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.get(
                "/api/v1/generations/gen_download_2/download"
            )
    finally:
        app.dependency_overrides.pop(require_verified_email, None)
        app.dependency_overrides.pop(current_user_id, None)
        app.dependency_overrides.pop(db_session, None)

    assert response.status_code == 200, response.text
    assert response.json() == {
        "url": "https://download.example/signed",
        "expires_in": 300,
    }
    assert calls == [("gen_download_2", "user_download_2")]
