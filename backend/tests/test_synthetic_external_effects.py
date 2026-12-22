"""Synthetic external-effects contract for the isolated staging rehearsal.

These tests pin three guarantees:
  * the synthetic identity is refused in production and requires a matching
    canonical UUID pair + fake provider outside production;
  * synthetic object storage round-trips locally without constructing or
    calling any AWS client;
  * object keys cannot escape the synthetic storage root or leave the V2
    storage prefixes.
"""
from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.services.storage import s3

SYNTHETIC_ID = "9e2eaf0d-6226-4a91-bcd8-e5bd17c4d0f1"


def _staging(**overrides):
    values = {
        "app_env": "staging",
        "environment": "staging",
        "generation_provider": "fake",
        "backend_public_url": "http://127.0.0.1:3000",
        "cors_allow_origins": ["http://127.0.0.1:3000"],
        "internal_api_secret": "x" * 64,
        "database_url": "postgresql+asyncpg://app:pw@postgres:5432/db",
        "aws_region": "us-east-1",
        "aws_access_key_id": "placeholder",
        "aws_secret_access_key": "placeholder",
        "aws_s3_bucket_name": "synthetic-bucket",
        "vividgen_external_effects_disabled": True,
        "vividgen_synthetic_instance_id": SYNTHETIC_ID,
        "vividgen_expected_synthetic_instance_id": SYNTHETIC_ID,
    }
    values.update(overrides)
    return values


def test_synthetic_mode_accepts_matching_identity_outside_production():
    settings = Settings(**_staging())
    assert settings.synthetic_external_effects_active is True


@pytest.mark.parametrize(
    "override",
    [
        {"vividgen_expected_synthetic_instance_id": "00000000-0000-4000-8000-000000000000"},
        {"vividgen_synthetic_instance_id": "not-a-uuid"},
        {"vividgen_synthetic_instance_id": SYNTHETIC_ID.upper()},
        {"generation_provider": "fal"},
    ],
)
def test_synthetic_mode_rejects_mismatched_or_non_fake_values(override):
    with pytest.raises(ValidationError, match="Synthetic external-effects mode"):
        Settings(**_staging(**override))


def test_production_refuses_synthetic_mode_and_fake_provider():
    base = {
        "app_env": "production",
        "environment": "production",
        "generation_provider": "fal",
        "backend_public_url": "https://api.example.test",
        "cors_allow_origins": ["https://app.example.test"],
        "internal_api_secret": "x" * 64,
        "database_url": "postgresql+asyncpg://postgres:postgres@localhost/db",
        "aws_region": "us-east-1",
        "aws_access_key_id": "configured",
        "aws_secret_access_key": "configured",
        "aws_s3_bucket_name": "private-bucket",
        "metrics_token": "metrics-token",
        "fal_key": "configured",
        "fal_webhook_url": "https://api.example.test/api/v1/webhooks/fal",
    }
    with pytest.raises(ValidationError, match="SYNTHETIC_MODE"):
        Settings(**base, vividgen_external_effects_disabled=True)
    with pytest.raises(ValidationError, match="GENERATION_PROVIDER\\(fake\\)"):
        Settings(**{**base, "generation_provider": "fake"})


@pytest.fixture
def synthetic_storage(monkeypatch, tmp_path):
    monkeypatch.setattr(s3.settings, "vividgen_external_effects_disabled", True)
    monkeypatch.setattr(s3.settings, "app_env", "staging")
    monkeypatch.setattr(s3.settings, "synthetic_storage_dir", str(tmp_path))
    monkeypatch.setattr(s3, "_client", None)
    constructed: list[int] = []

    def _boom(*args, **kwargs):
        constructed.append(1)
        raise AssertionError("AWS client must not be constructed in synthetic mode")

    monkeypatch.setattr(s3, "_new_client", _boom)
    yield tmp_path, constructed
    s3._presign_cached.cache_clear()


def test_synthetic_storage_round_trips_without_aws(synthetic_storage):
    root, constructed = synthetic_storage
    key = "uploads/input/a.png"
    bucket = s3.settings.aws_s3_bucket_name

    s3.upload_bytes(key, b"png-bytes", "image/png")
    assert s3.object_exists(key)
    assert s3.object_size(key) == len(b"png-bytes")
    assert s3.object_prefix(key, bytes_to_read=4) == b"png-"

    url, upload_key = s3.presign_upload("image/png", "png", "input")
    assert upload_key.startswith("uploads/")
    assert url.startswith(f"vividgen-synthetic://{bucket}/")
    assert s3.presign_download(key).startswith(f"vividgen-synthetic://{bucket}/")
    assert s3.presign_attachment_download(key, "clip.png").startswith(
        "vividgen-synthetic://"
    )

    destination = root / "downloaded.bin"
    s3.download_to_path(key, str(destination))
    assert destination.read_bytes() == b"png-bytes"

    s3.delete_object(key)
    assert not s3.object_exists(key)
    assert constructed == []


@pytest.mark.parametrize(
    "key",
    [
        "uploads/../../escape.png",
        "/uploads/absolute.png",
        "secrets/other.png",
        "uploads\\windows.png",
    ],
)
def test_synthetic_storage_refuses_escaping_or_out_of_prefix_keys(synthetic_storage, key):
    with pytest.raises(Exception):
        s3.upload_bytes(key, b"data", "image/png")
