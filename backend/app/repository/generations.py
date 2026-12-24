"""All Generation persistence goes through here. Services never import
`sqlalchemy.select` directly for Generation rows — that's the boundary this
layer exists to enforce, so swapping storage engines later only touches
this file."""
from datetime import datetime

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import load_only

from app.models.generation import Generation

# One bounded reconciliation page. `list_stuck` reads at most this many rows so a
# post-incident backlog is worked off over successive sweeps.
STUCK_GENERATION_PAGE_LIMIT = 200


class GenerationRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get(self, generation_id: str) -> Generation | None:
        return await self.session.get(Generation, generation_id)

    async def get_for_update(self, generation_id: str) -> Generation | None:
        # `populate_existing` is required, not an optimization: sessions are
        # created with expire_on_commit=False, so without it a second locking
        # read in the same session returns the already-loaded (stale) instance
        # instead of the committed row. Settlement code depends on this read to
        # see a cancellation or webhook that committed while the provider call
        # was in flight; stale attributes would silently overwrite that outcome.
        stmt = (
            select(Generation)
            .where(Generation.id == generation_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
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
        # Same identity-map caveat as `get_for_update`: a webhook handler must
        # observe the committed row, not a cached pre-callback copy.
        stmt = (
            select(Generation)
            .where(Generation.provider_request_id == provider_request_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def list_for_user(
        self,
        user_id: str,
        *,
        limit: int = 50,
        offset: int | None = 0,
        cursor_after: tuple[datetime, str] | None = None,
        query: str | None = None,
        generation_type: str | None = None,
        status: str = "all",
    ) -> list[Generation]:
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
                    Generation.metadata_json,
                    Generation.created_at,
                )
            )
            .where(Generation.user_id == user_id)
            # Include a unique tie-breaker so rows sharing the same database
            # timestamp have a stable relative order across page reads.
            .order_by(Generation.created_at.desc(), Generation.id.desc())
            .limit(limit)
        )
        if cursor_after is not None:
            created_at, generation_id = cursor_after
            stmt = stmt.where(
                or_(
                    Generation.created_at < created_at,
                    and_(Generation.created_at == created_at, Generation.id < generation_id),
                )
            )
        elif offset is not None:
            stmt = stmt.offset(offset)
        if query and query.strip():
            escaped = query.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            pattern = f"%{escaped}%"
            stmt = stmt.where(
                or_(
                    Generation.title.ilike(pattern, escape="\\"),
                    Generation.type.ilike(pattern, escape="\\"),
                    Generation.model_id.ilike(pattern, escape="\\"),
                )
            )
        if generation_type:
            stmt = stmt.where(Generation.type == generation_type)
        if status == "processing":
            stmt = stmt.where(
                Generation.status.in_(("queued", "reserving_credits", "processing", "postprocessing", "cancellation_requested"))
            )
        elif status == "completed":
            stmt = stmt.where(Generation.status == "completed")
        elif status == "failed":
            stmt = stmt.where(Generation.status.in_(("failed", "refunded")))
        return list((await self.session.execute(stmt)).scalars().all())

    async def list_stuck(
        self,
        cutoff,
        cursor: tuple[datetime, str] | None = None,
    ) -> list[Generation]:
        """Generations that have been non-terminal for longer than `cutoff`
        — the reconciliation scheduler's input query. See scheduler/tasks.py.

        Bounded so a post-incident backlog is worked off over successive
        sweeps instead of loading thousands of rows (and making one provider
        call each) in a single pass. `cursor` is supplied by the scheduler
        from its persisted reconciliation state.
        """
        stmt = (
            select(Generation)
            .where(
                Generation.status.in_(("queued", "processing", "postprocessing", "cancellation_requested")),
                Generation.created_at < cutoff,
            )
            .order_by(Generation.created_at, Generation.id)
            .limit(STUCK_GENERATION_PAGE_LIMIT)
        )
        if cursor is not None:
            created_at, generation_id = cursor
            stmt = stmt.where(
                or_(
                    Generation.created_at > created_at,
                    and_(Generation.created_at == created_at, Generation.id > generation_id),
                )
            )
        rows = list((await self.session.execute(stmt)).scalars().all())
        if not rows and cursor is not None:
            # Wrap once the scan reaches the end so a short final page does
            # not leave the scheduler idle while older rows remain stuck.
            rows = list((await self.session.execute(
                select(Generation)
                .where(
                    Generation.status.in_(("queued", "processing", "postprocessing", "cancellation_requested")),
                    Generation.created_at < cutoff,
                )
                .order_by(Generation.created_at, Generation.id)
                .limit(STUCK_GENERATION_PAGE_LIMIT)
            )).scalars().all())
        return rows

    async def count_active_for_user(self, user_id: str) -> int:
        # COUNT instead of hydrating every active Generation row (a wide table
        # with prompt/metadata) just to call len(). Runs on every submission.
        stmt = select(func.count(Generation.id)).where(
            Generation.user_id == user_id,
            # `cancellation_requested` still holds a reservation and may still
            # run, so it consumes a concurrency slot until a confirmed outcome
            # settles it (T06).
            Generation.status.in_((
                "queued", "reserving_credits", "processing", "postprocessing", "cancellation_requested",
            )),
        )
        return int((await self.session.execute(stmt)).scalar_one())

    def add(self, generation: Generation) -> None:
        self.session.add(generation)
