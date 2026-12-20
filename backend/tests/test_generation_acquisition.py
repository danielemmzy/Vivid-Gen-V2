"""Bounded provider-output acquisition using HTTPX streaming, without egress."""
import httpx
import pytest

from app.jobs import generation


class Chunks(httpx.AsyncByteStream):
    def __init__(self, chunks):
        self.chunks = chunks
        self.reads = 0
        self.closed = False

    async def __aiter__(self):
        for chunk in self.chunks:
            self.reads += 1
            yield chunk

    async def aclose(self):
        self.closed = True


def contained_response(monkeypatch, chunks, headers=None, status=200):
    stream = Chunks(chunks)
    original_client = httpx.AsyncClient
    transport = httpx.MockTransport(lambda request: httpx.Response(
        status, headers=headers or {}, stream=stream, request=request,
    ))
    monkeypatch.setattr(generation.httpx, "AsyncClient", lambda **kwargs: original_client(
        transport=transport, **kwargs,
    ))
    return stream


async def test_oversized_stream_aborts_and_removes_only_its_partial_file(monkeypatch, tmp_path):
    monkeypatch.setattr(generation.settings, "max_upload_bytes", 4)
    stream = contained_response(monkeypatch, [b"abc", b"def", b"ghi"])
    destination = tmp_path / "output.mp4"
    with pytest.raises(ValueError, match="size limit"):
        await generation._download("https://provider.test/output?token=synthetic", str(destination))
    assert not destination.exists()
    assert stream.reads < 3
    assert stream.closed


@pytest.mark.parametrize("declared", ["5", "not-a-size", "-1", "4"])
async def test_declared_size_is_validated_and_bound_to_acquired_bytes(monkeypatch, tmp_path, declared):
    monkeypatch.setattr(generation.settings, "max_upload_bytes", 4)
    stream = contained_response(monkeypatch, [b"abc"], headers={"content-length": declared})
    destination = tmp_path / "output.mp4"
    with pytest.raises(ValueError):
        await generation._download("https://provider.test/output", str(destination))
    assert not destination.exists()
    if declared != "4":
        assert stream.reads == 0


async def test_existing_destination_is_not_overwritten_or_removed(monkeypatch, tmp_path):
    contained_response(monkeypatch, [b"new"])
    destination = tmp_path / "existing.mp4"
    destination.write_bytes(b"preserved")
    with pytest.raises(FileExistsError):
        await generation._download("https://provider.test/output", str(destination))
    assert destination.read_bytes() == b"preserved"


async def test_exact_limit_preserves_exact_bytes(monkeypatch, tmp_path):
    monkeypatch.setattr(generation.settings, "max_upload_bytes", 4)
    contained_response(monkeypatch, [b"ab", b"cd"], headers={"content-length": "4"})
    destination = tmp_path / "output.mp4"
    await generation._download("https://provider.test/output", str(destination))
    assert destination.read_bytes() == b"abcd"


async def test_local_file_access_is_not_allowed_for_a_real_provider(monkeypatch, tmp_path):
    monkeypatch.setattr(generation.settings, "generation_provider", "fal")
    source = tmp_path / "private.txt"
    source.write_bytes(b"must-not-be-acquired")
    destination = tmp_path / "output.mp4"
    with pytest.raises(ValueError, match="local"):
        await generation._download(source.as_uri(), str(destination))
    assert not destination.exists()


async def test_only_fake_provider_fixtures_are_available_as_local_files(tmp_path):
    source = tmp_path / "untrusted.mp4"
    source.write_bytes(b"not-an-approved-fixture")
    destination = tmp_path / "output.mp4"
    with pytest.raises(ValueError, match="fixture"):
        await generation._download(source.as_uri(), str(destination))
    assert not destination.exists()


async def test_packaged_fake_fixture_remains_available(tmp_path):
    from app.services.providers.fake.client import _FIXTURES_DIR

    source = _FIXTURES_DIR / "sample.png"
    destination = tmp_path / "output.png"
    await generation._download(source.as_uri(), str(destination))
    assert destination.read_bytes() == source.read_bytes()


async def test_http_failure_does_not_disclose_the_signed_provider_url(monkeypatch, tmp_path):
    contained_response(monkeypatch, [b"denied"], status=403)
    destination = tmp_path / "output.mp4"
    with pytest.raises(ValueError) as failure:
        await generation._download("https://provider.test/output?secret=must-not-escape", str(destination))
    assert "must-not-escape" not in str(failure.value)
    assert not destination.exists()


@pytest.mark.parametrize("body,headers", [([], {}), ([b"x"], {"content-encoding": "gzip"})])
async def test_empty_or_encoded_body_is_not_adopted(monkeypatch, tmp_path, body, headers):
    contained_response(monkeypatch, body, headers=headers)
    destination = tmp_path / "output.mp4"
    with pytest.raises(ValueError):
        await generation._download("https://provider.test/output", str(destination))
    assert not destination.exists()
