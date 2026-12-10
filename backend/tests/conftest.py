"""Shared test env setup — every test module needs these settings present
before app.core.config is imported anywhere in the import chain."""
import os

import pytest

os.environ["APP_ENV"] = "test"
# Collection and unit tests must never inherit the V2 development database or
# queue. Integration fixtures replace these only after their isolation
# preflight succeeds.
os.environ["DATABASE_URL"] = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://disabled:disabled@127.0.0.1:1/vividgen_disabled",
)
os.environ["REDIS_URL"] = os.environ.get("TEST_REDIS_URL", "redis://:disabled@127.0.0.1:1/15")
os.environ["BACKEND_PUBLIC_URL"] = "http://127.0.0.1:1"
os.environ["INTERNAL_API_SECRET"] = "test-only-internal-secret-not-for-any-other-environment"
os.environ["FAL_WEBHOOK_URL"] = "http://127.0.0.1:1/api/v1/webhooks/fal"
os.environ["FAL_KEY"] = ""
os.environ["OPENAI_API_KEY"] = ""
os.environ["AWS_REGION"] = "us-east-1"
os.environ["AWS_ACCESS_KEY_ID"] = "test-only-no-access"
os.environ["AWS_SECRET_ACCESS_KEY"] = "test-only-no-access"
os.environ["AWS_S3_BUCKET_NAME"] = "vividgen-test-disabled-storage"
os.environ["POLAR_ACCESS_TOKEN"] = "test-disabled"
os.environ["EMAIL_PROVIDER"] = "capture"
os.environ["VIVIDGEN_TEST_EXTERNAL_EFFECTS_DISABLED"] = "true"


@pytest.fixture(autouse=True)
def disable_external_generation_provider(monkeypatch):
    """Unit and isolated integration tests must never use a paid provider."""
    from app.core.config import settings

    monkeypatch.setattr(settings, "generation_provider", "fake")
os.environ.setdefault("BACKEND_PUBLIC_URL", "http://localhost:8000")
os.environ.setdefault("INTERNAL_API_SECRET", "x" * 64)
os.environ.setdefault("FAL_KEY", "test")
os.environ.setdefault("FAL_WEBHOOK_URL", "http://localhost:8000/api/v1/webhooks/fal")
os.environ.setdefault("AWS_REGION", "us-east-1")
os.environ.setdefault("AWS_ACCESS_KEY_ID", "test")
os.environ.setdefault("AWS_SECRET_ACCESS_KEY", "test")
os.environ.setdefault("AWS_S3_BUCKET_NAME", "test")
