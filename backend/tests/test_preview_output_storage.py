"""A preview allowance is consumed only after storage confirms the output."""

import pytest

from app.core.exceptions import StorageUnavailableError
from app.jobs import preview


@pytest.mark.asyncio
async def test_missing_preview_object_is_not_usable(monkeypatch):
    monkeypatch.setattr(preview, "object_exists", lambda _key: False)

    with pytest.raises(StorageUnavailableError, match="not available in Vivid storage"):
        await preview._ensure_preview_available("previews/user/project/job.mp4")


@pytest.mark.asyncio
async def test_stored_preview_object_can_be_completed(monkeypatch):
    seen = []

    def exists(key):
        seen.append(key)
        return True

    monkeypatch.setattr(preview, "object_exists", exists)

    await preview._ensure_preview_available("previews/user/project/job.mp4")

    assert seen == ["previews/user/project/job.mp4"]
