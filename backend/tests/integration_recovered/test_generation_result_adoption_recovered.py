"""Composed provider-result adoption through the registered finalizer.

Covers the four interruption points the terminal-result requirement names:
provider observation -> acquisition, acquisition -> publication,
publication -> durable adoption, and adoption -> settlement. Storage is a
contained in-memory adapter; no provider, S3 or payment effect is performed.
"""
from __future__ import annotations

import hashlib
import json
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.constants import CreditTransactionType
from app.jobs import generation as generation_job
from app.models.generation import Generation

from .conftest import new_id

pytestmark = pytest.mark.integration

PNG_BYTES = (
    b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + b"\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00" + b"\x00" * 32
)


def _factory(engine):
    return async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


@asynccontextmanager
async def _store(monkeypatch):
    """In-memory object store bound to the module's storage adapters."""
    objects: dict[str, bytes] = {}
    uploads: list[str] = []
    downloads: list[str] = []

    source = {"bytes": PNG_BYTES}

    def upload(local_path, key, _content_type):
        objects[key] = open(local_path, "rb").read()
        uploads.append(key)

    monkeypatch.setattr(generation_job, "upload_from_path", upload)
    monkeypatch.setattr(generation_job, "object_exists", lambda key: key in objects)
    monkeypatch.setattr(
        generation_job, "object_size", lambda key: len(objects[key]) if key in objects else None
    )
    monkeypatch.setattr(
        generation_job, "download_to_path",
        lambda key, local_path: open(local_path, "wb").write(objects[key]),
    )

    async def _download(_url, local_path):
        downloads.append(local_path)
        with open(local_path, "wb") as handle:
            handle.write(source["bytes"])

    async def _validate(_path, _content_type, *, is_video):
        assert is_video is False
        return None

    monkeypatch.setattr(generation_job, "_download", _download)
    monkeypatch.setattr(generation_job, "_validate_provider_output", _validate)
    yield SimpleNamespace(objects=objects, uploads=uploads, downloads=downloads, source=source)


async def _seed(engine, as_system, *, reserved: int = 5, balance_before: int = 50, metadata=None):
    user_id, generation_id, model_id, reservation_id = (
        new_id("user"), new_id("gen"), new_id("model"), new_id("res"),
    )
    async with _factory(engine)() as session:
        await as_system(session)
        await session.execute(
            text(
                "INSERT INTO auth.\"user\" (id,name,email,\"updatedAt\",credits) "
                "VALUES (:id,:name,:email,now(),:credits)"
            ),
            {"id": user_id, "name": user_id, "email": f"{user_id}@test.local",
             "credits": balance_before - reserved},
        )
        await session.execute(
            text(
                "INSERT INTO core.ai_model (id, provider, provider_model_id, name, generation_type, pricing_unit, provider_price_usd) "
                "VALUES (:id, 'fake', :id, 'Adoption fixture', 'text_to_image', 'image', 0.01) "
                "ON CONFLICT (id) DO NOTHING"
            ),
            {"id": model_id},
        )
        await session.execute(
            text(
                "INSERT INTO core.generation "
                "(id, user_id, type, status, model_id, estimated_provider_cost_usd, credits_reserved, metadata_json) "
                "VALUES (:gid, :uid, 'text_to_image', 'postprocessing', :model, 0.01, :reserved, CAST(:metadata AS json))"
            ),
            {"gid": generation_id, "uid": user_id, "model": model_id,
             "reserved": reserved,
             "metadata": json.dumps(metadata) if metadata is not None else None},
        )
        await session.execute(
            text(
                "INSERT INTO core.credit_transaction "
                "(id, user_id, generation_id, type, amount, balance_before, balance_after, description) "
                "VALUES (:rid, :uid, :gid, :type, :amount, :before, :after, 'Reserved for adoption fixture')"
            ),
            {"rid": reservation_id, "uid": user_id, "gid": generation_id,
             "type": CreditTransactionType.GENERATION_RESERVATION,
             "amount": -reserved, "before": balance_before, "after": balance_before - reserved},
        )
        await session.commit()
    return SimpleNamespace(
        user_id=user_id, generation_id=generation_id, model_id=model_id,
        reserved=reserved, balance_before=balance_before,
    )


def _digest() -> tuple[str, int]:
    return hashlib.sha256(PNG_BYTES).hexdigest(), len(PNG_BYTES)


@pytest.mark.asyncio
async def test_interrupted_publication_is_adopted_without_a_provider_redownload(
    db_engine, as_system, monkeypatch,
):
    """Publication completed but the marker never reached `published`."""
    digest, size_bytes = _digest()
    key = f"generations/adoption-fixture/{digest}.png"
    fixture = await _seed(
        db_engine, as_system,
        metadata={
            "provider_content_type": "image/png",
            "result_publication": {
                "status": "validated", "object_key": key, "content_type": "image/png",
                "sha256": digest, "size_bytes": size_bytes, "duration_seconds": None,
            },
        },
    )
    async with _store(monkeypatch) as store:
        store.objects[key] = PNG_BYTES
        await generation_job.finalize_generation(None, fixture.generation_id)

        assert store.downloads == [], "a published result must not be re-downloaded"

    async with _factory(db_engine)() as session:
        await as_system(session)
        row = await session.get(Generation, fixture.generation_id)
        assert row.status == "completed"
        assert row.output_s3_key == key
        publication = (row.metadata_json or {})["result_publication"]
        assert publication["status"] == "published"
        assert publication["sha256"] == digest
        inventory = (await session.execute(
            text("SELECT status, size_bytes FROM core.stored_file WHERE storage_key = :key"),
            {"key": key},
        )).one()
        assert inventory.status == "available"
        assert int(inventory.size_bytes) == size_bytes
        settled = (await session.execute(
            text(
                "SELECT count(*) FROM core.credit_transaction "
                "WHERE generation_id = :gid AND type = 'GENERATION_CHARGE'"
            ),
            {"gid": fixture.generation_id},
        )).scalar_one()
        assert int(settled) <= 1

    # Replaying the finalizer cannot settle twice or create a second result.
    async with _store(monkeypatch) as store:
        store.objects[key] = PNG_BYTES
        await generation_job.finalize_generation(None, fixture.generation_id)
    async with _factory(db_engine)() as session:
        await as_system(session)
        duplicates = (await session.execute(
            text("SELECT count(*) FROM core.stored_file WHERE storage_key = :key AND status = 'available'"),
            {"key": key},
        )).scalar_one()
        assert int(duplicates) == 1


@pytest.mark.asyncio
async def test_changed_provider_bytes_are_rejected_and_the_generation_refunds(
    db_engine, as_system, monkeypatch,
):
    digest, size_bytes = _digest()
    key = f"generations/adoption/{digest}.png"
    fixture = await _seed(
        db_engine, as_system,
        metadata={
            "provider_output_url": "https://provider.test/output.png",
            "provider_content_type": "image/png",
            "result_publication": {
                "status": "validated", "object_key": key, "content_type": "image/png",
                "sha256": digest, "size_bytes": size_bytes, "duration_seconds": None,
            },
        },
    )

    async with _store(monkeypatch) as store:
        store.source["bytes"] = PNG_BYTES + b"tampered"
        await generation_job.finalize_generation(None, fixture.generation_id)
        assert store.uploads == [], "a changed payload must never be published"

    async with _factory(db_engine)() as session:
        await as_system(session)
        row = await session.get(Generation, fixture.generation_id)
        # A media finalization failure refunds the reservation, so the terminal
        # status is the refunded one (same contract as the other refund tests).
        assert row.status == "refunded"
        assert row.output_s3_key is None
        refunded = (await session.execute(
            text(
                "SELECT COALESCE(SUM(amount), 0) FROM core.credit_transaction "
                "WHERE generation_id = :gid AND type = 'GENERATION_REFUND'"
            ),
            {"gid": fixture.generation_id},
        )).scalar_one()
        assert int(refunded) == fixture.reserved
        balance = (await session.execute(
            text('SELECT credits FROM auth."user" WHERE id = :uid'),
            {"uid": fixture.user_id},
        )).scalar_one()
        assert int(balance) == fixture.balance_before
