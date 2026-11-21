"""Presigned-URL reuse and CloudFront key caching.

Both are pure CPU work that used to repeat on every request: signing measured
~2.4 ms per URL on this machine, and a project page signs two URLs per shot
every 4 seconds. Reusing a signature for a 30-second bucket keeps the same URL
contract (it never expires later than requested) while removing that repeated
work from polling. The CloudFront PEM used to be re-read and re-parsed for
every single signature.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import boto3
import pytest
from botocore.config import Config

from app.services.storage import s3


@pytest.fixture(autouse=True)
def _clear_caches():
    s3._presign_cached.cache_clear()
    s3._cloudfront_private_key.cache_clear()
    yield
    s3._presign_cached.cache_clear()
    s3._cloudfront_private_key.cache_clear()


def test_repeated_presign_within_one_bucket_signs_once(monkeypatch):
    monkeypatch.setattr(s3, "time", lambda: 1000.0)
    calls: list[str] = []

    def fake_sign(_operation, **kwargs):
        calls.append(kwargs["Params"]["Key"])
        return f"https://signed.example/{kwargs['Params']['Key']}/{len(calls)}"

    monkeypatch.setattr(s3._client, "generate_presigned_url", fake_sign)

    first = s3.presign_download("generations/user_a/clip.mp4")
    second = s3.presign_download("generations/user_a/clip.mp4")

    assert first == second
    assert len(calls) == 1, "The same key inside one bucket must not be signed twice"


def test_a_new_bucket_signs_again(monkeypatch):
    now = {"value": 1000.0}
    monkeypatch.setattr(s3, "time", lambda: now["value"])
    calls: list[str] = []

    def fake_sign(_operation, **kwargs):
        calls.append(kwargs["Params"]["Key"])
        return f"https://signed.example/{kwargs['Params']['Key']}/{len(calls)}"

    monkeypatch.setattr(s3._client, "generate_presigned_url", fake_sign)

    first = s3.presign_download("generations/user_a/clip.mp4")
    now["value"] += s3._PRESIGN_BUCKET_SECONDS + 1
    second = s3.presign_download("generations/user_a/clip.mp4")

    assert first != second
    assert len(calls) == 2


def test_short_lived_urls_bypass_the_cache(monkeypatch):
    monkeypatch.setattr(s3, "time", lambda: 1000.0)
    calls: list[int] = []

    def fake_sign(_operation, **kwargs):
        calls.append(kwargs["ExpiresIn"])
        return f"https://signed.example/{kwargs['ExpiresIn']}/{len(calls)}"

    monkeypatch.setattr(s3._client, "generate_presigned_url", fake_sign)

    s3.presign_download("generations/user_a/clip.mp4", expires=s3._PRESIGN_BUCKET_SECONDS)
    s3.presign_download("generations/user_a/clip.mp4", expires=s3._PRESIGN_BUCKET_SECONDS)

    assert calls == [s3._PRESIGN_BUCKET_SECONDS, s3._PRESIGN_BUCKET_SECONDS]


def test_real_signature_keeps_the_requested_expiry(monkeypatch):
    monkeypatch.setattr(s3, "time", lambda: 1000.0)

    url = s3.presign_download("generations/user_a/clip.mp4", expires=900)

    assert "X-Amz-Expires=900" in url
    assert "generations/user_a/clip.mp4" in url


def test_cloudfront_key_is_parsed_once(monkeypatch, tmp_path):
    key_file = tmp_path / "cloudfront.pem"
    key_file.write_text("not a real key; the parser is stubbed", encoding="utf-8")

    parsed: list[object] = []

    class _FakeKey:
        def sign(self, _message, _padding, _algorithm):
            return b"signature"

    def fake_loader(*_args, **_kwargs):
        parsed.append(1)
        return _FakeKey()

    monkeypatch.setattr(s3, "settings", SimpleNamespace(cloudfront_private_key_path=str(key_file)))
    monkeypatch.setattr(
        "cryptography.hazmat.primitives.serialization.load_pem_private_key", fake_loader
    )

    assert s3._rsa_signer(b"first") == b"signature"
    assert s3._rsa_signer(b"second") == b"signature"
    assert len(parsed) == 1, "The PEM must be parsed once per process, not once per signature"


def test_cached_url_keeps_its_requested_ttl_and_distinct_ttls_do_not_mix(monkeypatch):
    # Real SigV4 signing, but with placeholder credentials and no CDN settings:
    # presigning is local CPU work, so this needs neither the network nor the
    # developer's .env.
    client = boto3.client(
        "s3",
        region_name="us-east-1",
        aws_access_key_id="AKIAIOSFODNN7EXAMPLE",
        aws_secret_access_key="wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY",
        config=Config(signature_version="s3v4"),
    )
    monkeypatch.setattr(s3, "_client", client)
    monkeypatch.setattr(
        s3,
        "settings",
        SimpleNamespace(
            cdn_base_url="",
            cloudfront_key_pair_id="",
            cloudfront_private_key_path="",
            aws_s3_bucket_name="vividgen-test",
        ),
    )
    monkeypatch.setattr(s3, "time", lambda: 1000.0)

    short = s3.presign_download("generations/user_a/clip.mp4", expires=600)
    again = s3.presign_download("generations/user_a/clip.mp4", expires=600)
    longer = s3.presign_download("generations/user_a/clip.mp4", expires=1200)

    assert short == again
    assert "X-Amz-Expires=600" in short
    # `expires` is part of the cache key: a longer-lived URL must be signed
    # separately rather than served from the shorter entry.
    assert longer != short
    assert "X-Amz-Expires=1200" in longer


def test_failed_signing_is_not_cached_and_propagates(monkeypatch):
    monkeypatch.setattr(s3, "time", lambda: 1000.0)
    calls: list[str] = []

    def flaky_sign(_operation, **kwargs):
        calls.append(kwargs["Params"]["Key"])
        if len(calls) == 1:
            raise RuntimeError("signing backend hiccup")
        return f"https://signed.example/{kwargs['Params']['Key']}"

    monkeypatch.setattr(s3._client, "generate_presigned_url", flaky_sign)

    with pytest.raises(RuntimeError):
        s3.presign_download("generations/user_a/clip.mp4")

    url = s3.presign_download("generations/user_a/clip.mp4")

    assert url == "https://signed.example/generations/user_a/clip.mp4"
    assert len(calls) == 2, "A failed signature must not be cached as a result"


def test_concurrent_calls_never_return_another_keys_signature(monkeypatch):
    # lru_cache is not a lock: racing first calls may sign the same key twice.
    # That is harmless (identical URL contract); what must never happen is a
    # call receiving a different key's signature.
    monkeypatch.setattr(s3, "time", lambda: 1000.0)

    def fake_sign(_operation, **kwargs):
        return f"https://signed.example/{kwargs['Params']['Key']}"

    monkeypatch.setattr(s3._client, "generate_presigned_url", fake_sign)

    keys = [f"generations/user/concurrent_{i}.mp4" for i in range(4)]
    requested = keys * 2

    with ThreadPoolExecutor(max_workers=8) as executor:
        urls = list(executor.map(s3.presign_download, requested))

    assert urls == [f"https://signed.example/{key}" for key in requested]


def test_cached_signature_is_not_served_across_ownership(monkeypatch):
    from app.services.editor import snapshot

    monkeypatch.setattr(s3, "time", lambda: 1000.0)
    calls: list[str] = []

    def fake_sign(_operation, **kwargs):
        calls.append(kwargs["Params"]["Key"])
        return f"https://signed.example/{kwargs['Params']['Key']}"

    monkeypatch.setattr(s3._client, "generate_presigned_url", fake_sign)

    owner = "user_a"
    owned = SimpleNamespace(
        id="gen_owned",
        user_id=owner,
        status="completed",
        output_s3_key=f"{snapshot.GENERATION_PREFIX}/{owner}/clip.mp4",
        thumbnail_s3_key=None,
    )
    # Same storage key, but the row belongs to someone else: the ownership gate
    # must reject it before any cached signature is considered.
    foreign = SimpleNamespace(
        id="gen_foreign",
        user_id="user_b",
        status="completed",
        output_s3_key=f"{snapshot.GENERATION_PREFIX}/{owner}/clip.mp4",
        thumbnail_s3_key=None,
    )

    assert snapshot.generation_preview(owned, owner)["preview_url"].endswith("clip.mp4")
    assert snapshot.generation_preview(foreign, owner) is None
    assert len(calls) == 1


def test_eight_polls_at_25_shots_sign_each_url_once_per_bucket(monkeypatch):
    """Deterministic version of the T07 polling measurement (no wall clock)."""
    from app.services.editor import snapshot

    monkeypatch.setattr(s3, "time", lambda: 1000.0)
    signed: list[str] = []

    def fake_sign(_operation, **kwargs):
        signed.append(kwargs["Params"]["Key"])
        return f"https://signed.example/{kwargs['Params']['Key']}"

    monkeypatch.setattr(s3._client, "generate_presigned_url", fake_sign)

    user = "user_bench"
    shots = [
        SimpleNamespace(
            id=f"gen_{i}",
            user_id=user,
            status="completed",
            output_s3_key=f"{snapshot.GENERATION_PREFIX}/{user}/gen_{i}.mp4",
            thumbnail_s3_key=f"{snapshot.GENERATION_PREFIX}/{user}/gen_{i}.jpg",
        )
        for i in range(25)
    ]

    per_poll: list[int] = []
    for _ in range(8):
        before = len(signed)
        for shot in shots:
            assert snapshot.generation_preview(shot, user)["preview_url"]
        per_poll.append(len(signed) - before)

    # 50 URLs per response; only the first poll inside the bucket signs.
    assert per_poll == [50, 0, 0, 0, 0, 0, 0, 0]
    assert len(signed) == 50
    assert len(set(signed)) == 50  # vs 400 signatures without the cache
