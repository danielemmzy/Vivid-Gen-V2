"""Short-TTL download-signature cache: correctness and reuse.

Why: a project page asks for signatures on the same object keys every few
seconds (list rows, shot previews, editor overlays). Signing is pure CPU
(~2.4 ms per URL measured on the dev machine), so the cache reuses a signature
for at most one 30-second bucket. These tests pin that behaviour without
depending on a signed CloudFront key or an S3 round trip:

  * two requests for the same key in one bucket sign once;
  * a later bucket signs again (so the URL never outlives its requested TTL by
    more than one bucket);
  * short-lived requests (`expires <= 30`) bypass the cache entirely;
  * a different key is never served another key's signature.

Wall-clock timings on a shared dev machine are too noisy to assert on, so the
assertion is the exact number of signing calls.
"""
from __future__ import annotations

import pytest

from app.services.storage import s3


@pytest.fixture
def signer_calls(monkeypatch):
    """Count signatures without touching a real key file or boto3."""
    calls: list[str] = []

    def _fake_uncached(key: str, expires: int) -> str:
        calls.append(key)
        return f"https://signed.example/{key}?expires={expires}&n={len(calls)}"

    monkeypatch.setattr(s3, "_presign_uncached", _fake_uncached)
    s3._presign_cached.cache_clear()
    yield calls
    s3._presign_cached.cache_clear()


def test_same_key_in_one_bucket_signs_once(signer_calls, monkeypatch):
    monkeypatch.setattr(s3, "time", lambda: 1_000.0)
    first = s3.presign_download("users/u/clip.mp4", 900)
    second = s3.presign_download("users/u/clip.mp4", 900)

    assert first == second
    assert signer_calls == ["users/u/clip.mp4"]


def test_next_bucket_signs_again(signer_calls, monkeypatch):
    clock = iter([1_000.0, 1_000.0, 1_031.0, 1_031.0])
    monkeypatch.setattr(s3, "time", lambda: next(clock))

    s3.presign_download("users/u/clip.mp4", 900)
    s3.presign_download("users/u/clip.mp4", 900)  # same bucket, cached
    s3.presign_download("users/u/clip.mp4", 900)  # next bucket, re-signed

    assert signer_calls == ["users/u/clip.mp4", "users/u/clip.mp4"]


def test_short_expiry_bypasses_the_cache(signer_calls, monkeypatch):
    monkeypatch.setattr(s3, "time", lambda: 1_000.0)

    s3.presign_download("users/u/clip.mp4", 30)
    s3.presign_download("users/u/clip.mp4", 30)
    s3.presign_download("users/u/short.mp4", 10)
    s3.presign_download("users/u/short.mp4", 10)

    # `expires == _PRESIGN_BUCKET_SECONDS` is the boundary: a signature that
    # short must never be reused, because reuse could shorten its life. Values
    # below the boundary take the same uncached path.
    assert signer_calls == [
        "users/u/clip.mp4",
        "users/u/clip.mp4",
        "users/u/short.mp4",
        "users/u/short.mp4",
    ]


def test_distinct_keys_are_not_shared(signer_calls, monkeypatch):
    monkeypatch.setattr(s3, "time", lambda: 1_000.0)

    first = s3.presign_download("users/a/one.mp4", 900)
    second = s3.presign_download("users/b/two.mp4", 900)
    again = s3.presign_download("users/a/one.mp4", 900)

    assert first != second
    assert again == first
    assert signer_calls == ["users/a/one.mp4", "users/b/two.mp4"]
