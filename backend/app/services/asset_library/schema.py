"""Schema for the built-in asset-library manifest.

The manifest is the single source of truth for curated assets (no DB catalog).
It is validated by unit tests and by the sync script before anything is
uploaded, so a malformed entry can never reach the renderer.

Licensing policy encoded here:
- every shipped asset must be commercially usable (`license.commercial_use`);
- `cc_by` requires an attribution string;
- unknown capabilities/formats/categories are rejected rather than ignored;
- media paths are relative and may only live under `raster/` or `audio/`;
- a 3D-style asset is explicitly a pre-rendered raster, never an interactive
  3D claim.
"""
from __future__ import annotations

import re
from typing import Literal
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

CATEGORIES: tuple[str, ...] = (
    "images_backgrounds",
    "icons_stickers",
    "badges_cta",
    "frames_borders",
    "titles_lower_thirds",
    "three_d",
    "overlays_effects",
    "music_sfx",
)
Category = Literal[
    "images_backgrounds",
    "icons_stickers",
    "badges_cta",
    "frames_borders",
    "titles_lower_thirds",
    "three_d",
    "overlays_effects",
    "music_sfx",
]
RenderKind = Literal["full_frame", "raster_overlay", "audio"]
Capability = Literal["full_frame_overlay", "raster_overlay", "audio", "text_plate"]
Tier = Literal["free", "premium"]
LicenseKind = Literal["original", "cc0", "cc_by"]
MediaFormat = Literal["webp", "png", "mp3", "wav"]
OverlayPosition = Literal["top_left", "top_right", "bottom_left", "bottom_right"]
SizePreset = Literal["sm", "md", "lg"]

ALLOWED_CAPABILITIES = frozenset({"full_frame_overlay", "raster_overlay", "audio", "text_plate"})
RASTER_FORMATS = frozenset({"webp", "png"})
AUDIO_FORMATS = frozenset({"mp3", "wav"})
THREE_D_LABEL = "3D-style · pre-rendered image"

_ID_RE = re.compile(r"^lib_[a-z0-9_]{2,80}$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_VERSION_RE = re.compile(r"^\d{4}\.\d{1,2}\.\d{1,3}$")
_MEDIA_PATH_RE = re.compile(r"^(raster|audio)/[a-zA-Z0-9][a-zA-Z0-9_./-]*\.(webp|png|mp3|wav)$")
_SVG_PATH_RE = re.compile(r"^sources/[a-zA-Z0-9][a-zA-Z0-9_./-]*\.svg$")
_FORMAT_BY_EXTENSION = {"webp": "webp", "png": "png", "mp3": "mp3", "wav": "wav"}


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True, allow_inf_nan=False)


class License(_Model):
    kind: LicenseKind
    commercial_use: bool
    attribution: str | None = Field(default=None, max_length=200)
    url: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def _policy(self) -> License:
        if not self.commercial_use:
            raise ValueError("shipped assets must be cleared for commercial use")
        if self.kind == "cc_by" and not (self.attribution or "").strip():
            raise ValueError("cc_by assets require an attribution string")
        if self.url:
            parsed = urlparse(self.url)
            if parsed.scheme not in ("https", "http") or not parsed.netloc:
                raise ValueError("license.url must be an absolute http(s) URL")
        return self


class Media(_Model):
    path: str
    format: MediaFormat
    sha256: str
    width: int | None = Field(default=None, gt=0, le=16384)
    height: int | None = Field(default=None, gt=0, le=16384)
    duration_seconds: float | None = Field(default=None, gt=0, le=3600)

    @field_validator("path")
    @classmethod
    def _path(cls, value: str) -> str:
        if not _MEDIA_PATH_RE.match(value):
            raise ValueError("media.path must be a relative raster/ or audio/ file path")
        if ".." in value.split("/"):
            raise ValueError("media.path cannot traverse directories")
        extension = value.rsplit(".", 1)[-1].lower()
        if _FORMAT_BY_EXTENSION.get(extension) is None:
            raise ValueError(f"unsupported media extension: {extension}")
        return value

    @field_validator("sha256")
    @classmethod
    def _sha256(cls, value: str) -> str:
        if not _SHA256_RE.match(value):
            raise ValueError("sha256 must be 64 lowercase hex characters")
        return value

    @model_validator(mode="after")
    def _format_matches_extension(self) -> Media:
        extension = self.path.rsplit(".", 1)[-1].lower()
        if extension != self.format:
            raise ValueError(f"media.format {self.format!r} does not match path extension {extension!r}")
        if self.format in RASTER_FORMATS:
            if self.width is None or self.height is None:
                raise ValueError("raster media requires width and height")
            if self.duration_seconds is not None:
                raise ValueError("raster media cannot declare duration_seconds")
        elif self.format in AUDIO_FORMATS:
            if self.duration_seconds is None:
                raise ValueError("audio media requires duration_seconds")
            if self.width is not None or self.height is not None:
                raise ValueError("audio media cannot declare width/height")
        return self


class Defaults(_Model):
    position: OverlayPosition = "bottom_right"
    size: SizePreset = "md"
    opacity: float = Field(default=1.0, ge=0, le=1)


class TextSlot(_Model):
    position: OverlayPosition = "bottom_left"
    size: SizePreset = "md"
    max_chars: int = Field(default=48, gt=0, le=200)


class AssetEntry(_Model):
    id: str
    category: Category
    title: str = Field(min_length=1, max_length=120)
    tags: list[str] = Field(default_factory=list, max_length=20)
    tier: Tier = "free"
    render_kind: RenderKind
    capabilities: list[Capability] = Field(default_factory=list, max_length=8)
    media: Media
    source_svg: str | None = None
    license: License
    defaults: Defaults = Field(default_factory=Defaults)
    text_slot: TextSlot | None = None
    featured_in_editor: bool = False
    deprecated: bool = False

    @field_validator("id")
    @classmethod
    def _id(cls, value: str) -> str:
        if not _ID_RE.match(value):
            raise ValueError("id must match lib_<lowercase_slug>")
        return value

    @field_validator("tags")
    @classmethod
    def _tags(cls, values: list[str]) -> list[str]:
        cleaned: list[str] = []
        for value in values:
            tag = value.strip().lower()
            if not tag or len(tag) > 40:
                raise ValueError("tags must be non-empty and at most 40 characters")
            if tag not in cleaned:
                cleaned.append(tag)
        return cleaned

    @field_validator("capabilities")
    @classmethod
    def _capabilities(cls, values: list[str]) -> list[str]:
        for value in values:
            if value not in ALLOWED_CAPABILITIES:
                raise ValueError(f"unknown capability: {value}")
        if len(set(values)) != len(values):
            raise ValueError("capabilities must be unique")
        return values

    @field_validator("source_svg")
    @classmethod
    def _source_svg(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not _SVG_PATH_RE.match(value) or ".." in value.split("/"):
            raise ValueError("source_svg must be a relative sources/*.svg path")
        return value

    @model_validator(mode="after")
    def _kind_matches_media(self) -> AssetEntry:
        required = {
            "full_frame": "full_frame_overlay",
            "raster_overlay": "raster_overlay",
            "audio": "audio",
        }[self.render_kind]
        if required not in self.capabilities:
            raise ValueError(f"render_kind {self.render_kind!r} requires capability {required!r}")
        if self.render_kind == "audio" and self.media.format not in AUDIO_FORMATS:
            raise ValueError("audio assets must use mp3 or wav media")
        if self.render_kind in ("full_frame", "raster_overlay") and self.media.format not in RASTER_FORMATS:
            raise ValueError("raster assets must use webp or png media")
        if self.text_slot is not None and "text_plate" not in self.capabilities:
            raise ValueError("text_slot requires the text_plate capability")
        if "text_plate" in self.capabilities and self.text_slot is None:
            raise ValueError("text_plate capability requires a text_slot")
        if self.category == "three_d" and self.render_kind != "raster_overlay":
            raise ValueError("3D-style assets must be pre-rendered rasters")
        if self.category == "music_sfx" and self.render_kind != "audio":
            raise ValueError("music_sfx assets must be audio")
        if self.featured_in_editor and self.deprecated:
            raise ValueError("a deprecated asset cannot be featured")
        return self

    @property
    def display_label(self) -> str | None:
        return THREE_D_LABEL if self.category == "three_d" else None

    @property
    def mime_type(self) -> str:
        return {
            "webp": "image/webp",
            "png": "image/png",
            "mp3": "audio/mpeg",
            "wav": "audio/wav",
        }[self.media.format]


class Manifest(_Model):
    version: str
    assets: list[AssetEntry] = Field(default_factory=list)

    @field_validator("version")
    @classmethod
    def _version(cls, value: str) -> str:
        if not _VERSION_RE.match(value):
            raise ValueError("version must look like YYYY.MM.N")
        return value

    @model_validator(mode="after")
    def _integrity(self) -> Manifest:
        ids: set[str] = set()
        paths: set[str] = set()
        for asset in self.assets:
            if asset.id in ids:
                raise ValueError(f"duplicate asset id: {asset.id}")
            ids.add(asset.id)
            if asset.media.path in paths:
                raise ValueError(f"duplicate media path: {asset.media.path}")
            paths.add(asset.media.path)
        return self

    def by_id(self, asset_id: str) -> AssetEntry | None:
        return next((asset for asset in self.assets if asset.id == asset_id), None)

    @property
    def featured(self) -> list[AssetEntry]:
        return [asset for asset in self.assets if asset.featured_in_editor and not asset.deprecated]
