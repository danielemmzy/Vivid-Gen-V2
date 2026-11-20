"""All Generation persistence goes through here. Services never import
`sqlalchemy.select` directly for Generation rows — that's the boundary this
layer exists to enforce, so swapping storage engines later only touches
this file."""
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import load_only

from app.models.generation import Generation


class GenerationRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get(self, generation_id: str) -> Generation | None:
        return await self.session.get(Generation, generation_id)

    async def get_for_update(self, generation_id: str) -> Generation | None:
        stmt = select(Generation).where(Generation.id == generation_id).with_for_update()
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def get_owned(self, generation_id: str, user_id: str) -> Generation | None:
        stmt = select(Generation).where(Generation.id == generation_id, Generation.user_id == user_id)
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def rename(self, generation_id: str, user_id: str, title: str) -> Generation | None:
        row = await self.get_owned(generation_id, user_id)
        if row:
            row.title = title
        return row

    async def get_by_idempotency_key(self, user_id: str, idempotency_key: str) -> Generation | None:
        stmt = select(Generation).where(
            Generation.user_id == user_id, Generation.idempotency_key == idempotency_key
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def get_by_provider_request_id_for_update(self, provider_request_id: str) -> Generation | None:
        stmt = select(Generation).where(Generation.provider_request_id == provider_request_id).with_for_update()
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def list_for_user(self, user_id: str, *, limit: int = 50, offset: int = 0) -> list[Generation]:
        stmt = (
            select(Generation).options(
                load_only(
                    Generation.id,
                    Generation.status,
                    Generation.type,
                    Generation.model_id,
                    Generation.duration_seconds,
                    Generation.resolution,
                    Generation.aspect_ratio,
                    Generation.title,
                    Generation.credits_reserved,
                    Generation.credits_charged,
                    Generation.estimated_provider_cost_usd,
                    Generation.actual_provider_cost_usd,
                    Generation.actual_cost_source,
                    Generation.retry_count,
                    Generation.output_s3_key,
                    Generation.thumbnail_s3_key,
                    Generation.error_code,
                    Generation.error_message,
                    Generation.created_at,
                )
            )
            .where(Generation.user_id == user_id)
            .order_by(Generation.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        return list((await self.session.execute(stmt)).scalars().all())

    async def list_stuck(self, cutoff) -> list[Generation]:
        """Generations that have been non-terminal for longer than `cutoff`
        — the reconciliation scheduler's input query. See scheduler/tasks.py.

        Bounded so a post-incident backlog is worked off over successive
        sweeps instead of loading thousands of rows (and making one provider
        call each) in a single pass.
        """
        stmt = (
            select(Generation)
            .where(
                Generation.status.in_(("queued", "processing", "postprocessing")),
                Generation.created_at < cutoff,
            )
            .order_by(Generation.created_at)
            .limit(200)
        )
        return list((await self.session.execute(stmt)).scalars().all())

    async def count_active_for_user(self, user_id: str) -> int:
        # COUNT instead of hydrating every active Generation row (a wide table
        # with prompt/metadata) just to call len(). Runs on every submission.
        stmt = select(func.count(Generation.id)).where(
            Generation.user_id == user_id,
            Generation.status.in_(("queued", "reserving_credits", "processing", "postprocessing")),
        )
        return int((await self.session.execute(stmt)).scalar_one())

    def add(self, generation: Generation) -> None:
        self.session.add(generation)
