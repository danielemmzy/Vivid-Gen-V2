"""Pure editor-timeline contract: v1 -> v2 normalisation, validation, revision.

This module deliberately has no database, router, storage, or FFmpeg imports so
the same rules can be unit-tested without infrastructure. Phase 1 wires it into
`PUT /projects/{id}/editor-timeline`; Phase 2 consumes the normalised document
when building a `RenderManifest`.

The stored JSON keeps the frontend's camelCase keys (`shotId`, `trimStart`,
`assetId`, ...). Pydantic aliases do the translation and `model_dump(by_alias=True)`
is the only representation that should be persisted.

Rules (see docs/EDITOR_AND_ASSET_LIBRARY_PLAN.md section 4.1):
- v1 documents are accepted and always upgraded to v2.
- `version` must be 1 or 2; unknown versions are rejected, never guessed.
- Bounds: 300 clips, 500 text layers, 100 audio layers, 200 asset layers,
  500 KB serialised, 3600 s timeline window.
- Fades are `none | fade`, duration 0..0.5 s. v1 `dissolve`/`wipe` normalise to
  `none` because the renderer never implemented them.
- `revision` is server-owned. `base_revision` must equal the stored revision or
  the save is rejected with a conflict; the caller never sets the next value.
"""
from __future__ import annotations

import json
import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from app.core.exceptions import EditorTimelineConflict, EditorTimelineInvalid

TIMELINE_VERSION = 2
MAX_CLIPS = 300
MAX_TEXT_LAYERS = 500
MAX_AUDIO_LAYERS = 100
MAX_ASSET_LAYERS = 200
MAX_TIMELINE_BYTES = 500_000
MAX_TIMELINE_SECONDS = 3600.0
MAX_CLIP_SOURCE_SECONDS = 600.0
MAX_FADE_SECONDS = 0.5
DEFAULT_FADE_SECONDS = 0.3
MAX_TEXT_CHARS = 500
MAX_AUDIO_FADE_SECONDS = 10.0

TransitionKind = Literal["none", "fade"]
OverlayPosition = Literal["top_left", "top_right", "bottom_left", "bottom_right"]
TextPosition = Literal[
    "top_left", "top_right", "bottom_left", "bottom_right",
    "center", "top_center", "bottom_center",
]
SizePreset = Literal["sm", "md", "lg"]
TextStyle = Literal["title", "caption", "label"]
AudioKind = Literal["music", "voice", "sfx"]
AudioSource = Literal["upload", "brand_kit", "library"]
AspectRatio = Literal["16:9", "9:16", "1:1", "4:5"]

_LEGACY_TRANSITIONS = {"dissolve", "wipe"}
_DEFAULT_TEXT_POSITION: dict[str, str] = {
    "title": "top_center",
    "caption": "bottom_center",
    "label": "center",
}


class _Model(BaseModel):
    model_config = ConfigDict(
        extra="ignore",
        populate_by_name=True,
        allow_inf_nan=False,
    )


class EditorClip(_Model):
    id: str = Field(min_length=1, max_length=120)
    shot_id: str = Field(alias="shotId", min_length=1, max_length=128)
    title: str = Field(default="", max_length=200)
    prompt: str = Field(default="", max_length=2000)
    duration: float = Field(gt=0, le=MAX_CLIP_SOURCE_SECONDS)
    trim_start: float = Field(default=0, alias="trimStart", ge=0)
    trim_end: float = Field(default=0, alias="trimEnd", ge=0)
    transition: TransitionKind = "none"
    transition_duration: float = Field(
        default=DEFAULT_FADE_SECONDS,
        alias="transitionDuration",
        ge=0,
        le=MAX_FADE_SECONDS,
    )
    volume: float = Field(default=100, ge=0, le=100)
    muted: bool = False
    generation_id: str | None = Field(default=None, alias="generationId", max_length=128)

    @model_validator(mode="after")
    def _trim_within_source(self) -> EditorClip:
        if self.trim_start + self.trim_end >= self.duration:
            raise ValueError("trimStart + trimEnd must be shorter than duration")
        return self

    @property
    def output_duration(self) -> float:
        return self.duration - self.trim_start - self.trim_end


class EditorTextLayer(_Model):
    id: str = Field(min_length=1, max_length=120)
    text: str = Field(default="", max_length=MAX_TEXT_CHARS)
    start: float = Field(default=0, ge=0, le=MAX_TIMELINE_SECONDS)
    duration: float = Field(default=3, gt=0, le=MAX_TIMELINE_SECONDS)
    style: TextStyle = "caption"
    position: TextPosition | None = None
    size: SizePreset | None = None

    @model_validator(mode="after")
    def _timing_within_window(self) -> EditorTextLayer:
        if self.start + self.duration > MAX_TIMELINE_SECONDS:
            raise ValueError("start + duration exceeds the 3600 s timeline window")
        return self


class EditorAudioLayer(_Model):
    id: str = Field(min_length=1, max_length=120)
    name: str = Field(default="", max_length=200)
    asset_id: str | None = Field(default=None, alias="assetId", max_length=256)
    source: AudioSource = "upload"
    start: float = Field(default=0, ge=0, le=MAX_TIMELINE_SECONDS)
    duration: float = Field(default=1, gt=0, le=MAX_TIMELINE_SECONDS)
    volume: float = Field(default=80, ge=0, le=100)
    kind: AudioKind = "music"
    loop: bool = False
    fade_in: float = Field(default=0, alias="fadeIn", ge=0, le=MAX_AUDIO_FADE_SECONDS)
    fade_out: float = Field(default=0, alias="fadeOut", ge=0, le=MAX_AUDIO_FADE_SECONDS)
    muted: bool = False

    @model_validator(mode="after")
    def _timing_within_window(self) -> EditorAudioLayer:
        if self.start + self.duration > MAX_TIMELINE_SECONDS:
            raise ValueError("start + duration exceeds the 3600 s timeline window")
        if self.fade_in + self.fade_out > self.duration:
            raise ValueError("fadeIn + fadeOut cannot exceed the layer duration")
        return self


class EditorAssetLayer(_Model):
    id: str = Field(min_length=1, max_length=120)
    asset_id: str = Field(alias="assetId", min_length=1, max_length=256)
    catalog_version: str | None = Field(default=None, alias="catalogVersion", max_length=64)
    start: float = Field(default=0, ge=0, le=MAX_TIMELINE_SECONDS)
    duration: float = Field(default=3, gt=0, le=MAX_TIMELINE_SECONDS)
    position: OverlayPosition = "bottom_right"
    size: SizePreset = "md"
    opacity: float = Field(default=1.0, ge=0, le=1)
    text: str | None = Field(default=None, max_length=120)

    @model_validator(mode="after")
    def _timing_within_window(self) -> EditorAssetLayer:
        if self.start + self.duration > MAX_TIMELINE_SECONDS:
            raise ValueError("start + duration exceeds the 3600 s timeline window")
        return self


class EditorCaptions(_Model):
    enabled: bool = True


class EditorTimeline(_Model):
    version: Literal[2] = TIMELINE_VERSION
    revision: int = Field(default=0, ge=0)
    catalog_version: str | None = Field(default=None, alias="catalogVersion", max_length=64)
    clips: list[EditorClip] = Field(default_factory=list, max_length=MAX_CLIPS)
    text_layers: list[EditorTextLayer] = Field(
        default_factory=list, alias="textLayers", max_length=MAX_TEXT_LAYERS
    )
    audio_layers: list[EditorAudioLayer] = Field(
        default_factory=list, alias="audioLayers", max_length=MAX_AUDIO_LAYERS
    )
    asset_layers: list[EditorAssetLayer] = Field(
        default_factory=list, alias="assetLayers", max_length=MAX_ASSET_LAYERS
    )
    captions: EditorCaptions = Field(default_factory=EditorCaptions)
    aspect_ratio: AspectRatio = Field(default="16:9", alias="aspectRatio")
    zoom: float = Field(default=1, ge=0.25, le=4)
    selected_id: str | None = Field(default=None, alias="selectedId", max_length=128)


@dataclass(frozen=True)
class TimelineSave:
    """The exact document to persist plus the server-assigned revision."""

    revision: int
    timeline: dict[str, Any]


def stored_revision(timeline: Mapping[str, Any] | None) -> int:
    """The revision of a stored document. Missing or malformed -> 0."""
    if not isinstance(timeline, Mapping):
        return 0
    value = timeline.get("revision", 0)
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return 0
    return value


def _invalid(errors: list[dict[str, str]], message: str = "The editor timeline is invalid") -> EditorTimelineInvalid:
    return EditorTimelineInvalid(message, details={"errors": errors})


def _as_list(document: dict[str, Any], key: str, limit: int, errors: list[dict[str, str]]) -> list[Any]:
    value = document.get(key, [])
    if not isinstance(value, list):
        errors.append({"path": key, "message": "must be a list"})
        return []
    if len(value) > limit:
        errors.append({"path": key, "message": f"may contain at most {limit} items"})
    return value


def _serialized_size(document: Any) -> int | None:
    try:
        return len(
            json.dumps(
                document,
                ensure_ascii=False,
                separators=(",", ":"),
                allow_nan=False,
            ).encode("utf-8")
        )
    except (TypeError, ValueError):
        return None


def _normalise_document(raw: Mapping[str, Any]) -> dict[str, Any]:
    errors: list[dict[str, str]] = []
    version = raw.get("version")
    if isinstance(version, bool) or version not in (1, 2):
        raise _invalid(
            [{"path": "version", "message": "must be 1 or 2"}],
            "Unsupported editor timeline version",
        )
    if _serialized_size(raw) is None:
        raise _invalid([{"path": "timeline", "message": "contains non-finite or non-JSON values"}])
    if _serialized_size(raw) > MAX_TIMELINE_BYTES:
        raise EditorTimelineInvalid(
            "Editor timeline is too large",
            details={"errors": [{"path": "timeline", "message": "must be 500 KB or smaller"}]},
        )

    document = dict(raw)
    document["version"] = TIMELINE_VERSION
    document.setdefault("revision", 0)

    clips = _as_list(document, "clips", MAX_CLIPS, errors)
    normalised_clips: list[Any] = []
    for index, clip in enumerate(clips):
        if not isinstance(clip, dict):
            normalised_clips.append(clip)
            continue
        item = dict(clip)
        if item.get("transition") in _LEGACY_TRANSITIONS:
            item["transition"] = "none"
        if item.get("transition") == "fade":
            item.setdefault("transitionDuration", DEFAULT_FADE_SECONDS)
        normalised_clips.append(item)
    document["clips"] = normalised_clips

    text_layers = _as_list(document, "textLayers", MAX_TEXT_LAYERS, errors)
    normalised_text: list[Any] = []
    for layer in text_layers:
        if not isinstance(layer, dict):
            normalised_text.append(layer)
            continue
        item = dict(layer)
        style = item.get("style")
        if isinstance(style, str):
            item.setdefault("position", _DEFAULT_TEXT_POSITION.get(style))
        item.setdefault("size", "md")
        normalised_text.append(item)
    document["textLayers"] = normalised_text

    audio_layers = _as_list(document, "audioLayers", MAX_AUDIO_LAYERS, errors)
    normalised_audio: list[Any] = []
    for layer in audio_layers:
        if not isinstance(layer, dict):
            normalised_audio.append(layer)
            continue
        item = dict(layer)
        if "source" not in item:
            asset_id = item.get("assetId")
            if isinstance(asset_id, str) and asset_id.startswith("brandkit:"):
                item["source"] = "brand_kit"
            elif isinstance(asset_id, str) and asset_id.startswith("library:"):
                item["source"] = "library"
            else:
                item["source"] = "upload"
        normalised_audio.append(item)
    document["audioLayers"] = normalised_audio

    asset_layers = _as_list(document, "assetLayers", MAX_ASSET_LAYERS, errors)
    document["assetLayers"] = list(asset_layers)
    if "captions" not in document:
        document["captions"] = {"enabled": True}

    if errors:
        raise _invalid(errors)
    size = _serialized_size(document)
    if size is None:
        raise _invalid([{"path": "timeline", "message": "contains non-finite or non-JSON values"}])
    if size > MAX_TIMELINE_BYTES:
        raise EditorTimelineInvalid(
            "Editor timeline is too large",
            details={"errors": [{"path": "timeline", "message": "must be 500 KB or smaller"}]},
        )
    return document


def _pydantic_errors(exc: ValidationError) -> list[dict[str, str]]:
    mapped: list[dict[str, str]] = []
    for error in exc.errors():
        path = ".".join(str(part) for part in error.get("loc", ())) or "timeline"
        mapped.append({"path": path, "message": str(error.get("msg", "invalid value"))})
    return mapped


def normalize_timeline(raw: Mapping[str, Any]) -> EditorTimeline:
    """Validate and upgrade a v1/v2 document. Raises EditorTimelineInvalid."""
    if not isinstance(raw, Mapping):
        raise _invalid([{"path": "timeline", "message": "must be an object"}])
    document = _normalise_document(raw)
    try:
        timeline = EditorTimeline.model_validate(document)
    except ValidationError as exc:
        raise _invalid(_pydantic_errors(exc)) from exc
    _validate_fade_neighbours(timeline)
    return timeline


def _validate_fade_neighbours(timeline: EditorTimeline) -> None:
    """A fade cannot be longer than 45% of either adjacent clip."""
    errors: list[dict[str, str]] = []
    for index, clip in enumerate(timeline.clips):
        if clip.transition != "fade" or index + 1 >= len(timeline.clips):
            continue
        neighbour = timeline.clips[index + 1]
        limit = 0.45 * min(clip.output_duration, neighbour.output_duration)
        if clip.transition_duration > limit + 1e-9:
            errors.append({
                "path": f"clips.{index}.transitionDuration",
                "message": (
                    f"fade {clip.transition_duration:.3f}s is longer than 45% of an "
                    f"adjacent clip ({limit:.3f}s max)"
                ),
            })
    if errors:
        raise _invalid(errors)


def prepare_timeline_save(
    raw: Mapping[str, Any],
    *,
    base_revision: int,
    stored: Mapping[str, Any] | None,
) -> TimelineSave:
    """Apply the optimistic-concurrency rule and return the document to write.

    The router must hold a row lock (`SELECT ... FOR UPDATE`) around this call so
    two concurrent saves cannot both read the same revision. This function is
    pure: it never writes or mutates `stored`.
    """
    if isinstance(base_revision, bool) or not isinstance(base_revision, int) or base_revision < 0:
        raise _invalid([{"path": "base_revision", "message": "must be a non-negative integer"}])
    current = stored_revision(stored)
    if base_revision != current:
        raise EditorTimelineConflict(
            "This project was edited somewhere else. Reload the latest timeline before saving.",
            details={
                "current_revision": current,
                "current_timeline": dict(stored) if isinstance(stored, Mapping) else None,
            },
        )
    timeline = normalize_timeline(raw)
    timeline.revision = current + 1
    return TimelineSave(
        revision=timeline.revision,
        timeline=timeline.model_dump(by_alias=True, mode="json"),
    )


def canonical_json(document: Mapping[str, Any]) -> str:
    """Stable compact JSON used for size checks and change detection."""
    return json.dumps(document, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def seconds(value: float) -> float:
    """Round a timeline value to milliseconds, matching FFmpeg precision."""
    if not math.isfinite(value):
        raise ValueError("timeline seconds must be finite")
    return round(float(value), 3)
