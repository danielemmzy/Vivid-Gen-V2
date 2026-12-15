from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.exceptions import InvalidGenerationParamsError
from app.models.admin_review import AdminReviewCase
from app.models.ai_model import AIModel
from app.models.generation import Generation
from app.routers.admin import list_review_cases
from .conftest import new_id

pytestmark = pytest.mark.integration


@pytest.mark.asyncio
async def test_review_queue_cursor_pages_tied_cases_once_and_binds_status(db_engine, as_system):
    factory = async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)
    user_id = new_id("user")
    model_id = (await _model_id(factory, as_system))
    detected_at = datetime(2026, 12, 1, 12, tzinfo=UTC)
    marker = f"page-marker-{uuid4().hex}"
    case_ids = [f"review_page_{uuid4().hex[:12]}_{index}" for index in range(4)]

    async with factory() as session:
        await as_system(session)
        generations = []
        for _index, _case_id in enumerate(case_ids):
            generation_id = new_id("gen")
            generations.append(generation_id)
            session.add(Generation(
                id=generation_id,
                user_id=user_id,
                type="text_to_image",
                status="processing",
                model_id=model_id,
                metadata_json={},
            ))
        await session.flush()
        for index, (case_id, generation_id) in enumerate(zip(case_ids, generations, strict=True)):
            session.add(AdminReviewCase(
                id=case_id,
                generation_id=generation_id,
                user_id=user_id,
                provider="fal",
                status="open" if index < 3 else "resolved",
                reason=f"synthetic {marker} pagination case",
                evidence_json={},
                detected_at=detected_at,
            ))
        await session.commit()

        first = await list_review_cases(
            status="open", limit=2, cursor=None, q=marker, session=session,
        )
        second = await list_review_cases(
            status="open", limit=2, cursor=first["next_cursor"], q=marker, session=session,
        )

        with pytest.raises(InvalidGenerationParamsError):
            await list_review_cases(
                status="resolved", limit=2, cursor=first["next_cursor"], q=marker, session=session,
            )

    ordered_open_cases = sorted(case_ids[:3])
    assert [case["id"] for case in first["cases"]] == ordered_open_cases[:2]
    assert first["next_cursor"]
    assert [case["id"] for case in second["cases"]] == ordered_open_cases[2:]
    assert second["next_cursor"] is None


async def _model_id(factory, as_system):
    async with factory() as session:
        await as_system(session)
        model = (await session.execute(select(AIModel).limit(1))).scalar_one()
        return model.id
