"""V2 Phase 11, completed: BrandKit CRUD. Applying a brand kit to a video
happens in orchestration/render_manifest_builder.py, not here; this
router only manages the brand kit records themselves.

gap-closure: intro_asset_id/outro_asset_id existed on the BrandKit model
since migration 0003 but were never accepted by Create/Update — a user
could store an intro/outro clip reference only by editing the DB row
directly. Added to both request schemas below. A DELETE endpoint was
also simply missing.
"""
from uuid import uuid4

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BrandKitPricingUnavailable, VividGenError
from app.dependencies import current_user_id, db_session
from app.models.brand_kit import BrandKit
from app.models.temporary_upload import TemporaryUpload
from app.repository.brand_kits import BrandKitRepository
from app.services.entitlements import EntitlementDenied, get_user_entitlement
from app.services.storage.inventory import register_stored_file
from app.services.storage.s3 import presign_download
from app.services.storage.upload_records import require_validated_direct_uploads

router = APIRouter(prefix="/brand-kits", tags=["brand-kits"])


class BrandKitNotFoundError(VividGenError):
    http_status = 404
    code = "BRAND_KIT_NOT_FOUND"


class CreateBrandKitRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    logo_s3_key: str | None = None
    watermark_s3_key: str | None = None
    default_music_s3_key: str | None = None
    primary_color: str | None = Field(default=None, max_length=16)
    secondary_color: str | None = Field(default=None, max_length=16)
    font_family: str | None = Field(default=None, max_length=120)
    caption_style: str = "minimal"
    cta_text: str | None = Field(default=None, max_length=200)
    voice_id: str | None = None
    intro_asset_id: str | None = None
    outro_asset_id: str | None = None


class UpdateBrandKitRequest(BaseModel):
    name: str | None = None
    logo_s3_key: str | None = None
    watermark_s3_key: str | None = None
    default_music_s3_key: str | None = None
    primary_color: str | None = None
    secondary_color: str | None = None
    font_family: str | None = None
    caption_style: str | None = None
    cta_text: str | None = None
    voice_id: str | None = None
    intro_asset_id: str | None = None
    outro_asset_id: str | None = None


def _dict(kit: BrandKit) -> dict:
    return {
        "id": kit.id, "name": kit.name,
        "logo_url": presign_download(kit.logo_s3_key) if kit.logo_s3_key else None,
        "watermark_url": presign_download(kit.watermark_s3_key) if kit.watermark_s3_key else None,
        "default_music_url": presign_download(kit.default_music_s3_key) if kit.default_music_s3_key else None,
        "primary_color": kit.primary_color, "secondary_color": kit.secondary_color,
        "font_family": kit.font_family, "caption_style": kit.caption_style,
        "cta_text": kit.cta_text, "voice_id": kit.voice_id,
        "intro_asset_id": kit.intro_asset_id, "outro_asset_id": kit.outro_asset_id,
    }


async def _register_brand_kit_files(session: AsyncSession, kit: BrandKit) -> None:
    file_fields = (
        (kit.logo_s3_key, "image"),
        (kit.watermark_s3_key, "image"),
        (kit.default_music_s3_key, "audio"),
    )
    for key, kind in file_fields:
        if not key:
            continue
        upload = (await session.execute(
            select(TemporaryUpload).where(
                TemporaryUpload.object_key == key,
                TemporaryUpload.user_id == kit.user_id,
            )
        )).scalar_one_or_none()
        await register_stored_file(
            session,
            user_id=kit.user_id,
            storage_key=key,
            category="branding",
            source_record_type="brand_kit",
            source_record_id=kit.id,
            content_type=upload.verified_content_type if upload else None,
            size_bytes=upload.actual_size_bytes if upload else None,
            metadata={"brand_kit_field": kind},
        )


@router.post("")
async def create_brand_kit(body: CreateBrandKitRequest, user_id: str = Depends(current_user_id), session: AsyncSession = Depends(db_session)):
    entitlement = await get_user_entitlement(session, user_id)
    lock_key = f"brand-kit-create:{user_id}"
    await session.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:lock_key, 0))"), {"lock_key": lock_key})
    count = int((await session.execute(
        select(func.count(BrandKit.id)).where(BrandKit.user_id == user_id)
    )).scalar_one())
    if count >= 1:
        raise BrandKitPricingUnavailable(
            "An additional brand kit needs its own credit price and your approval. That purchase is not available yet.",
            details={"current": count, "quote_required": True},
        )
    if entitlement["plan_key"] == "free":
        advanced_fields = {
            "default_music_s3_key": body.default_music_s3_key,
            "intro_asset_id": body.intro_asset_id,
            "outro_asset_id": body.outro_asset_id,
            "voice_id": body.voice_id,
        }
        enabled_advanced_fields = sorted(name for name, value in advanced_fields.items() if value)
        if enabled_advanced_fields:
            raise EntitlementDenied(
                "Music, intro/outro assets, and saved voice options require a paid plan.",
                details={"plan_key": "free", "features": enabled_advanced_fields},
            )
    await require_validated_direct_uploads(
        session,
        user_id=user_id,
        keys=[body.logo_s3_key, body.watermark_s3_key, body.default_music_s3_key],
        attach=True,
    )
    kit = BrandKit(id="brand_" + uuid4().hex, user_id=user_id, **body.model_dump())
    BrandKitRepository(session).add(kit)
    await _register_brand_kit_files(session, kit)
    await session.commit()
    return _dict(kit)


@router.get("")
async def list_brand_kits(user_id: str = Depends(current_user_id), session: AsyncSession = Depends(db_session)):
    kits = await BrandKitRepository(session).list_for_user(user_id)
    return {"brand_kits": [_dict(k) for k in kits]}


@router.get("/{brand_kit_id}")
async def get_brand_kit(brand_kit_id: str, user_id: str = Depends(current_user_id), session: AsyncSession = Depends(db_session)):
    kit = await BrandKitRepository(session).get_owned(brand_kit_id, user_id)
    if not kit:
        raise BrandKitNotFoundError("Brand kit not found", details={"brand_kit_id": brand_kit_id})
    return _dict(kit)


@router.patch("/{brand_kit_id}")
async def update_brand_kit(brand_kit_id: str, body: UpdateBrandKitRequest, user_id: str = Depends(current_user_id), session: AsyncSession = Depends(db_session)):
    kit = await BrandKitRepository(session).get_owned(brand_kit_id, user_id)
    if not kit:
        raise BrandKitNotFoundError("Brand kit not found", details={"brand_kit_id": brand_kit_id})
    values = body.model_dump(exclude_unset=True)
    entitlement = await get_user_entitlement(session, user_id)
    if entitlement["plan_key"] == "free":
        advanced_fields = {
            "default_music_s3_key": values.get("default_music_s3_key"),
            "intro_asset_id": values.get("intro_asset_id"),
            "outro_asset_id": values.get("outro_asset_id"),
            "voice_id": values.get("voice_id"),
        }
        enabled_advanced_fields = sorted(name for name, value in advanced_fields.items() if value)
        if enabled_advanced_fields:
            raise EntitlementDenied(
                "Music, intro/outro assets, and saved voice options require a paid plan.",
                details={"plan_key": "free", "features": enabled_advanced_fields},
            )
    await require_validated_direct_uploads(
        session,
        user_id=user_id,
        keys=[values.get("logo_s3_key"), values.get("watermark_s3_key"), values.get("default_music_s3_key")],
        attach=True,
    )
    for field, value in values.items():
        setattr(kit, field, value)
    await _register_brand_kit_files(session, kit)
    await session.commit()
    return _dict(kit)


@router.delete("/{brand_kit_id}")
async def delete_brand_kit(brand_kit_id: str, user_id: str = Depends(current_user_id), session: AsyncSession = Depends(db_session)):
    """gap-closure: previously there was no way to delete a brand kit
    through the API at all."""
    kit = await BrandKitRepository(session).get_owned(brand_kit_id, user_id)
    if not kit:
        raise BrandKitNotFoundError("Brand kit not found", details={"brand_kit_id": brand_kit_id})
    await session.delete(kit)
    await session.commit()
    return {"deleted": True, "brand_kit_id": brand_kit_id}
