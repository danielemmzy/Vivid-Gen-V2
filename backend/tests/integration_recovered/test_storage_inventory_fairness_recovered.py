"""Database-backed progress tests for legacy storage-size reconciliation."""
from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.jobs import storage_inventory
from app.models.stored_file import StoredFile

pytestmark = pytest.mark.integration


@pytest.mark.asyncio
async def test_failed_full_page_does_not_starve_newer_readable_inventory_rows(
    db_engine, as_system, monkeypatch,
):
    run_id = uuid4().hex
    # Earlier runs leave synthetic rows in this persistent test DB. Defer only
    # those uniquely prefixed test fixtures so they cannot contaminate this
    # run's global scheduler candidate page.
    async with async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)() as session:
        await as_system(session)
        prior_runs = (await session.execute(
            select(StoredFile).where(StoredFile.id.like("sf_fair_%"))
        )).scalars().all()
        defer_until = (datetime.now(UTC) + timedelta(days=1)).isoformat()
        for record in prior_runs:
            metadata = dict(record.metadata_json or {})
            metadata["size_reconciliation"] = {
                "attempts": 1,
                "next_attempt_at": defer_until,
            }
            record.metadata_json = metadata
        await session.commit()

    records = [
        StoredFile(
            id=f"sf_fair_{run_id}_{index:03d}",
            user_id=f"user_fair_{run_id}",
            storage_key=f"isolated-test/{run_id}/{index:03d}",
            category="upload",
            source_record_type="legacy_asset",
            status="reconciliation_required",
            size_bytes=None,
            metadata_json={},
        )
        for index in range(101)
    ]
    async with async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)() as session:
        await as_system(session)
        session.add_all(records)
        await session.flush()
        # Force an unambiguous deterministic order: the 101st row is newer.
        for index, record in enumerate(records):
            await session.execute(
                StoredFile.__table__.update()
                .where(StoredFile.id == record.id)
                .values(created_at=datetime(2026, 1, 1, tzinfo=UTC) + timedelta(minutes=index))
            )
        await session.commit()

    @asynccontextmanager
    async def isolated_system_session():
        async with async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)() as session:
            await as_system(session)
            yield session

    checked_keys: list[str] = []

    def fake_size(storage_key: str) -> int:
        checked_keys.append(storage_key)
        if storage_key.endswith("/100"):
            return 8192
        raise TimeoutError("synthetic isolated storage HEAD timeout")

    monkeypatch.setattr(storage_inventory, "system_session", isolated_system_session)
    monkeypatch.setattr(storage_inventory, "object_size", fake_size)

    first_count = await storage_inventory.reconcile_stored_file_sizes(limit=100)
    second_count = await storage_inventory.reconcile_stored_file_sizes(limit=100)

    assert first_count == 100
    assert second_count == 1
    assert len(checked_keys) == 101
    assert checked_keys[-1].endswith("/100")

    async with async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)() as verify:
        await as_system(verify)
        persisted = list((await verify.execute(
            select(StoredFile).where(StoredFile.id.like(f"sf_fair_{run_id}_%"))
        )).scalars().all())
    by_id = {record.id: record for record in persisted}
    latest = by_id[f"sf_fair_{run_id}_100"]
    assert latest.size_bytes == 8192
    assert latest.size_verified_at is not None
    assert latest.status == "available"
    assert latest.reconciliation_error is None
    assert "size_reconciliation" not in (latest.metadata_json or {})

    failed = by_id[f"sf_fair_{run_id}_000"]
    assert failed.size_bytes is None
    assert failed.status == "reconciliation_required"
    assert failed.reconciliation_error == "TimeoutError"
    retry = failed.metadata_json["size_reconciliation"]
    assert retry["attempts"] == 1
    assert retry["next_attempt_at"]
    assert len(persisted) == 101
    # No S3 object is created or deleted; rows remain uniquely scoped to this
    # test run for auditable readback and cannot collide with another run.
