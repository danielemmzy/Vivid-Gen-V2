"""Unpriced full-quality renders must fail before creating work or touching storage."""

import pytest

from app.core.exceptions import ExportPricingUnavailable
from app.routers.projects import render_editor_timeline
from app.services.export.service import ExportService


class _NoDatabaseCalls:
    async def execute(self, *_args, **_kwargs):
        pytest.fail("unquoted export must be rejected before database work")


@pytest.mark.asyncio
async def test_manual_editor_master_render_is_blocked_before_database_work():
    with pytest.raises(ExportPricingUnavailable):
        await render_editor_timeline("project-1", None, "user-1", _NoDatabaseCalls())


@pytest.mark.asyncio
async def test_export_creation_is_blocked_before_project_lookup():
    with pytest.raises(ExportPricingUnavailable):
        await ExportService(_NoDatabaseCalls()).create_export(
            "user-1", "project-1", platform="youtube", aspect_ratio="16:9",
        )
