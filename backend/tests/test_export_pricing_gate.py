"""Unpriced full-quality renders must fail before creating work or touching storage."""

import pytest

from app.core.exceptions import ExportPricingUnavailable, ProjectNotFoundError
from app.routers.projects import render_editor_timeline
from app.services.export.service import ExportService


class _NoDatabaseCalls:
    async def execute(self, *_args, **_kwargs):
        pytest.fail("unquoted export must be rejected before database work")


class _MissingProjectSession:
    async def execute(self, *_args, **_kwargs):
        class Result:
            def scalar_one_or_none(self):
                return None

        return Result()


@pytest.mark.asyncio
async def test_manual_editor_master_render_is_blocked_before_database_work():
    with pytest.raises(ExportPricingUnavailable):
        await render_editor_timeline("project-1", None, "user-1", _NoDatabaseCalls())


@pytest.mark.asyncio
async def test_export_checks_project_ownership_before_pricing_gate():
    with pytest.raises(ProjectNotFoundError):
        await ExportService(_MissingProjectSession()).create_export(
            "user-1", "project-1", platform="youtube", aspect_ratio="16:9",
        )
