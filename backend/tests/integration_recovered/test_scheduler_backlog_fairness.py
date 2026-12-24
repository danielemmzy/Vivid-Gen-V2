from datetime import datetime, timezone
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.repository.generations import GenerationRepository
from app.scheduler import tasks
from app.scheduler.tasks import _STUCK_GENERATION_CHECKPOINT_KEY
from .conftest import new_id

pytestmark = pytest.mark.integration


@pytest.mark.asyncio
async def test_stuck_scan_advances_across_pages_when_redis_cursor_is_unavailable(
    db_engine, as_system, monkeypatch,
):
    """Unresolved early rows must not starve later rows across scheduler restarts."""
    model_id = new_id("model")
    generation_ids = [new_id("gen") for _ in range(205)]
    new_arrival_id = new_id("gen")
    created_at = datetime(1800, 1, 1, tzinfo=timezone.utc)
    factory = async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        await as_system(session)
        previous_checkpoint = (await session.execute(text("""
            SELECT cursor_created_at, cursor_id
            FROM core.scheduler_checkpoint WHERE checkpoint_key = :key
        """), {"key": _STUCK_GENERATION_CHECKPOINT_KEY})).one_or_none()
        await session.execute(text(
            "DELETE FROM core.scheduler_checkpoint WHERE checkpoint_key = :key"
        ), {"key": _STUCK_GENERATION_CHECKPOINT_KEY})
        await session.execute(text("""
            INSERT INTO core.ai_model (id, provider, provider_model_id, name, generation_type,
                                       pricing_unit, provider_price_usd)
            VALUES (:id, 'fake', :provider_model_id, 'Backlog fairness fixture',
                    'text_to_image', 'image', 0.01)
        """), {"id": model_id, "provider_model_id": model_id})
        for index, generation_id in enumerate(generation_ids):
            await session.execute(text("""
                INSERT INTO core.generation
                    (id, user_id, type, status, model_id, provider_request_id,
                     estimated_provider_cost_usd, credits_reserved, metadata_json,
                     created_at, updated_at)
                VALUES (:id, 'synthetic-backlog-user', 'text_to_image', 'processing',
                        :model_id, :request_id, 0.01, 7,
                        '{"reconciliation":{"status":"required"}}'::json,
                        :created_at, :created_at)
            """), {
                "id": generation_id,
                "model_id": model_id,
                "request_id": f"synthetic-request-{generation_id}",
                "created_at": created_at.replace(microsecond=index),
            })
        await session.commit()

    scanned_pages: list[list[str]] = []
    original_list_stuck = GenerationRepository.list_stuck

    async def record_page(repository, cutoff, cursor=None):
        rows = await original_list_stuck(repository, cutoff, cursor=cursor)
        page_ids = [row.id for row in rows]
        scanned_pages.append(page_ids)
        return rows

    async def redis_unavailable():
        raise ConnectionError("synthetic isolated Redis cursor outage")

    monkeypatch.setattr(GenerationRepository, "list_stuck", record_page)
    monkeypatch.setattr(tasks, "get_queue", redis_unavailable, raising=False)
    monkeypatch.setattr(tasks.settings, "generation_provider", "fake")
    monkeypatch.setattr(tasks.settings, "stuck_generation_minutes", 1)

    original_warning = tasks.logger.warning
    halfway_interrupt = True
    processed_warnings = 0

    def interrupt_halfway(event, *args, **kwargs):
        nonlocal halfway_interrupt, processed_warnings
        if event == "reconciliation_required_admin_review":
            processed_warnings += 1
            if halfway_interrupt and processed_warnings == 100:
                halfway_interrupt = False
                raise RuntimeError("synthetic scheduler interruption halfway through the page")
        return original_warning(event, *args, **kwargs)

    monkeypatch.setattr(tasks.logger, "warning", interrupt_halfway)

    original_save = tasks._save_stuck_generation_cursor
    fail_once = True

    async def fail_checkpoint_once(session, row):
        nonlocal fail_once
        if fail_once:
            fail_once = False
            raise RuntimeError("synthetic interruption before page checkpoint commit")
        await original_save(session, row)

    monkeypatch.setattr(tasks, "_save_stuck_generation_cursor", fail_checkpoint_once)

    try:
        # A mid-page process failure leaves the old checkpoint in place.
        with pytest.raises(RuntimeError, match="halfway through the page"):
            await tasks.sweep_stuck_generations()
        # A later pass processes the page but fails while saving its cursor.
        with pytest.raises(RuntimeError, match="synthetic interruption"):
            await tasks.sweep_stuck_generations()
        # With the checkpoint still unchanged, the page is replayed safely.
        await tasks.sweep_stuck_generations()
        async with factory() as session:
            await as_system(session)
            await session.execute(text("""
                INSERT INTO core.generation
                    (id, user_id, type, status, model_id, provider_request_id,
                     estimated_provider_cost_usd, credits_reserved, metadata_json,
                     created_at, updated_at)
                VALUES (:id, 'synthetic-backlog-user', 'text_to_image', 'processing',
                        :model_id, :request_id, 0.01, 7,
                        '{"reconciliation":{"status":"required"}}'::json,
                        :created_at, :created_at)
            """), {
                "id": new_arrival_id,
                "model_id": model_id,
                "request_id": f"synthetic-request-{new_arrival_id}",
                "created_at": datetime(1801, 1, 1, tzinfo=timezone.utc),
            })
            await session.commit()
        # A fresh invocation has no process-local cursor and resumes from the
        # durable checkpoint written by the previous invocation.
        await tasks.sweep_stuck_generations()

        first_page = set(scanned_pages[0])
        replayed_page = set(scanned_pages[1])
        checkpoint_retry_page = set(scanned_pages[2])
        second_page = set(scanned_pages[3])
        assert first_page
        assert replayed_page == first_page
        assert checkpoint_retry_page == first_page
        assert second_page
        assert second_page - checkpoint_retry_page
        assert len(first_page | second_page) > 200
        assert set(generation_ids) | {new_arrival_id} <= first_page | second_page
    finally:
        async with factory() as session:
            await as_system(session)
            await session.execute(
                text("DELETE FROM core.generation WHERE id = ANY(:ids)"),
                {"ids": generation_ids + [new_arrival_id]},
            )
            await session.execute(text("DELETE FROM core.ai_model WHERE id = :id"), {"id": model_id})
            if previous_checkpoint:
                await session.execute(text("""
                    INSERT INTO core.scheduler_checkpoint
                        (checkpoint_key, cursor_created_at, cursor_id)
                    VALUES (:key, :created_at, :cursor_id)
                    ON CONFLICT (checkpoint_key) DO UPDATE SET
                        cursor_created_at = EXCLUDED.cursor_created_at,
                        cursor_id = EXCLUDED.cursor_id
                """), {
                    "key": _STUCK_GENERATION_CHECKPOINT_KEY,
                    "created_at": previous_checkpoint.cursor_created_at,
                    "cursor_id": previous_checkpoint.cursor_id,
                })
            else:
                await session.execute(text(
                    "DELETE FROM core.scheduler_checkpoint WHERE checkpoint_key = :key"
                ), {"key": _STUCK_GENERATION_CHECKPOINT_KEY})
            await session.commit()


@pytest.mark.asyncio
async def test_a_finished_short_sweep_leaves_no_cursor_that_skips_same_instant_rows(
    db_engine, as_system, monkeypatch,
):
    """A row created at the cursor's instant must still be reconciled.

    Regression: a sweep that saw the whole remaining backlog still persisted
    the last row as its cursor. A generation written at exactly that
    `created_at` with a lower id then sorted before the cursor and was never
    visited (`repaired=1` with the refused record untouched), so a refused
    financial settlement never recorded its review case.
    """
    from app.scheduler import tasks
    from app.scheduler.tasks import _STUCK_GENERATION_CHECKPOINT_KEY

    factory = async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)
    created_at = datetime(1800, 6, 1, tzinfo=timezone.utc)
    high_id, low_id = f"gen_z{new_id('a')}", f"gen_a{new_id('b')}"
    model_id = new_id("model")
    visited: list[list[str]] = []
    original_list_stuck = GenerationRepository.list_stuck

    async def record_page(repository, cutoff, cursor=None):
        rows = await original_list_stuck(repository, cutoff, cursor=cursor)
        visited.append([row.id for row in rows])
        return rows

    async def no_cursor_needed():
        return None

    monkeypatch.setattr(GenerationRepository, "list_stuck", record_page)
    monkeypatch.setattr(tasks.settings, "stuck_generation_minutes", 1)

    async with factory() as session:
        await as_system(session)
        previous_checkpoint = (await session.execute(text("""
            SELECT cursor_created_at, cursor_id
            FROM core.scheduler_checkpoint WHERE checkpoint_key = :key
        """), {"key": _STUCK_GENERATION_CHECKPOINT_KEY})).one_or_none()
        await session.execute(text(
            "DELETE FROM core.scheduler_checkpoint WHERE checkpoint_key = :key"
        ), {"key": _STUCK_GENERATION_CHECKPOINT_KEY})
        await session.execute(text("""
            INSERT INTO core.ai_model (id, provider, provider_model_id, name, generation_type,
                                       pricing_unit, provider_price_usd)
            VALUES (:id, 'fake', :provider_model_id, 'Cursor fairness fixture',
                    'text_to_image', 'image', 0.01)
        """), {"id": model_id, "provider_model_id": model_id})

        async def add_row(row_id: str) -> None:
            await session.execute(text("""
                INSERT INTO core.generation
                    (id, user_id, type, status, model_id, provider_request_id,
                     estimated_provider_cost_usd, credits_reserved, metadata_json,
                     created_at, updated_at)
                VALUES (:id, 'synthetic-cursor-user', 'text_to_image', 'processing',
                        :model_id, :request_id, 0.01, 7,
                        '{"reconciliation":{"status":"required"}}'::json,
                        :created_at, :created_at)
            """), {
                "id": row_id,
                "model_id": model_id,
                "request_id": f"synthetic-request-{row_id}",
                "created_at": created_at,
            })

        await add_row(high_id)
        await session.commit()
    try:
        # First sweep sees the whole backlog (one row): the cursor is released.
        await tasks.sweep_stuck_generations()
        async with factory() as session:
            await as_system(session)
            checkpoint = (await session.execute(text("""
                SELECT cursor_created_at, cursor_id
                FROM core.scheduler_checkpoint WHERE checkpoint_key = :key
            """), {"key": _STUCK_GENERATION_CHECKPOINT_KEY})).one_or_none()
        # No row at all, or a row with both cursor columns cleared, is "no cursor".
        if checkpoint is not None:
            assert checkpoint.cursor_created_at is None and checkpoint.cursor_id is None, (
                "a sweep that saw the whole backlog must not leave a cursor behind"
            )

        # A later row written at the same instant but sorting first is seen.
        async with factory() as session:
            await as_system(session)
            await session.execute(text("""
                INSERT INTO core.generation
                    (id, user_id, type, status, model_id, provider_request_id,
                     estimated_provider_cost_usd, credits_reserved, metadata_json,
                     created_at, updated_at)
                VALUES (:id, 'synthetic-cursor-user', 'text_to_image', 'processing',
                        :model_id, :request_id, 0.01, 7,
                        '{"reconciliation":{"status":"required"}}'::json,
                        :created_at, :created_at)
            """), {
                "id": low_id,
                "model_id": model_id,
                "request_id": f"synthetic-request-{low_id}",
                "created_at": created_at,
            })
            await session.commit()

        await tasks.sweep_stuck_generations()
        assert low_id in visited[-1], (
            f"same-instant row sorted before the sticky cursor was never scanned: {visited}"
        )
        assert high_id in visited[-1]
    finally:
        async with factory() as session:
            await as_system(session)
            await session.execute(
                text("DELETE FROM core.generation WHERE id = ANY(:ids)"),
                {"ids": [high_id, low_id]},
            )
            await session.execute(text("DELETE FROM core.ai_model WHERE id = :id"), {"id": model_id})
            if previous_checkpoint:
                await session.execute(text("""
                    INSERT INTO core.scheduler_checkpoint
                        (checkpoint_key, cursor_created_at, cursor_id)
                    VALUES (:key, :created_at, :cursor_id)
                    ON CONFLICT (checkpoint_key) DO UPDATE SET
                        cursor_created_at = EXCLUDED.cursor_created_at,
                        cursor_id = EXCLUDED.cursor_id
                """), {
                    "key": _STUCK_GENERATION_CHECKPOINT_KEY,
                    "created_at": previous_checkpoint.cursor_created_at,
                    "cursor_id": previous_checkpoint.cursor_id,
                })
            else:
                await session.execute(text(
                    "DELETE FROM core.scheduler_checkpoint WHERE checkpoint_key = :key"
                ), {"key": _STUCK_GENERATION_CHECKPOINT_KEY})
            await session.commit()
