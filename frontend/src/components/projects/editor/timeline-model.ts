/**
 * Pure editor timeline model (Phase 0).
 *
 * Mirrors `backend/app/services/editor/timeline.py` for preview maths and v1
 * upgrades. The server still validates on save; nothing here writes or renders.
 * Kept dependency-free so `node --experimental-strip-types --test` can run it
 * without a bundler, jsdom, or React.
 */
import type {
  AspectRatio,
  AudioSource,
  EditorAssetLayerV2,
  EditorAudioLayerV2,
  EditorClipV2,
  EditorTextLayerV2,
  EditorTimelineV2,
  OverlayPosition,
  RenderSummary,
  SizePreset,
  TextPosition,
  TextStyle,
  TransitionKind,
} from "./types.ts";

export const MAX_FADE_SECONDS = 0.5;
export const DEFAULT_FADE_SECONDS = 0.3;
export const MAX_FADE_NEIGHBOUR_RATIO = 0.45;
export const MAX_TIMELINE_SECONDS = 3600;
// Mirrors backend/app/core/config.py. The accepted preview response replaces
// this fallback if the server is configured with a different cap.
export const DEFAULT_PREVIEW_MAX_SECONDS = 30;
export const MAX_CLIPS = 300;
export const MAX_TEXT_LAYERS = 500;
export const MAX_AUDIO_LAYERS = 100;
export const MAX_ASSET_LAYERS = 200;
export const MAX_TIMELINE_BYTES = 500_000;

const LEGACY_TRANSITIONS = new Set(["dissolve", "wipe"]);
const DEFAULT_TEXT_POSITION: Record<TextStyle, TextPosition> = {
  title: "top_center",
  caption: "bottom_center",
  label: "center",
};
const POSITIONS = new Set<OverlayPosition>([
  "top_left",
  "top_right",
  "bottom_left",
  "bottom_right",
]);
const TEXT_POSITIONS = new Set<TextPosition>([
  ...POSITIONS,
  "center",
  "top_center",
  "bottom_center",
]);
const SIZES = new Set<SizePreset>(["sm", "md", "lg"]);
const ASPECT_RATIOS = new Set<AspectRatio>(["16:9", "9:16", "1:1", "4:5"]);

export class TimelineModelError extends Error {
  readonly path: string;

  constructor(path: string, message: string) {
    super(`${path}: ${message}`);
    this.name = "TimelineModelError";
    this.path = path;
  }
}

export type StaleReason =
  | "never_rendered"
  | "timeline_edited"
  | "shot_regenerated";

export interface FadeTransition {
  index: number;
  duration: number;
  offset: number;
}

export interface FadeSchedule {
  durations: number[];
  transitions: FadeTransition[];
  outputDuration: number;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function round(value: number, places = 3): number {
  const factor = 10 ** places;
  return Math.round(value * factor) / factor;
}

function clamp(value: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, value));
}

function requireString(value: unknown, path: string): string {
  if (typeof value !== "string" || value.length === 0) {
    throw new TimelineModelError(path, "must be a non-empty string");
  }
  return value;
}

function requireNumber(value: unknown, path: string): number {
  if (typeof value !== "number" || !Number.isFinite(value)) {
    throw new TimelineModelError(path, "must be a finite number");
  }
  return value;
}

function optionalString(value: unknown): string | null {
  return typeof value === "string" && value.length > 0 ? value : null;
}

function optionalNumber(value: unknown, fallback: number): number {
  return typeof value === "number" && Number.isFinite(value) ? value : fallback;
}

function optionalBoolean(value: unknown, fallback: boolean): boolean {
  return typeof value === "boolean" ? value : fallback;
}

/** Source duration minus trims. Throws on a clip that cannot render. */
export function clipOutputDuration(clip: EditorClipV2): number {
  const duration = clip.duration - clip.trimStart - clip.trimEnd;
  if (
    !Number.isFinite(duration) ||
    clip.duration <= 0 ||
    clip.trimStart < 0 ||
    clip.trimEnd < 0 ||
    duration <= 0
  ) {
    throw new TimelineModelError(
      `clips.${clip.id}`,
      "trimmed duration must be positive",
    );
  }
  return duration;
}

/**
 * The fade actually previewable between two clips. The server rejects an
 * over-long fade with 422; for the approximate DOM preview we clamp instead of
 * lying about overlap.
 */
export function effectiveTransitionDuration(
  clip: EditorClipV2,
  next: EditorClipV2,
): number {
  if (clip.transition !== "fade") return 0;
  const requested = clamp(
    clip.transitionDuration ?? DEFAULT_FADE_SECONDS,
    0,
    MAX_FADE_SECONDS,
  );
  const limit =
    MAX_FADE_NEIGHBOUR_RATIO *
    Math.min(clipOutputDuration(clip), clipOutputDuration(next));
  return round(clamp(requested, 0, Math.max(0, limit)));
}

export function buildFadeSchedule(clips: EditorClipV2[]): FadeSchedule {
  const durations = clips.map((clip) => round(clipOutputDuration(clip)));
  if (durations.length === 0) {
    return { durations, transitions: [], outputDuration: 0 };
  }

  const transitions: FadeTransition[] = [];
  let current = durations[0] ?? 0;
  for (let index = 0; index < durations.length - 1; index += 1) {
    const clip = clips[index];
    const next = clips[index + 1];
    if (!clip || !next) break;
    const duration = effectiveTransitionDuration(clip, next);
    transitions.push({ index, duration, offset: round(current - duration) });
    current = current + (durations[index + 1] ?? 0) - duration;
  }
  return { durations, transitions, outputDuration: round(current) };
}

export function timelineDuration(
  timeline: Pick<EditorTimelineV2, "clips">,
): number {
  return buildFadeSchedule(timeline.clips).outputDuration;
}

export interface ClipWindow {
  index: number;
  clip: EditorClipV2;
  /** Absolute start on the rendered timeline, after overlaps. */
  start: number;
  end: number;
  duration: number;
  fadeIn: number;
  fadeOut: number;
}

/**
 * Where each clip sits on the output timeline. Mirrors `buildFadeSchedule`
 * (a fade overlaps the two neighbours), so the DOM preview and the duration
 * label agree with the renderer instead of using a naive sum.
 */
export function clipWindows(clips: EditorClipV2[]): ClipWindow[] {
  const schedule = buildFadeSchedule(clips);
  return clips.map((clip, index) => {
    const start =
      index === 0 ? 0 : (schedule.transitions[index - 1]?.offset ?? 0);
    const duration = schedule.durations[index] ?? 0;
    const fadeIn =
      index === 0 ? 0 : (schedule.transitions[index - 1]?.duration ?? 0);
    const fadeOut = schedule.transitions[index]?.duration ?? 0;
    return {
      index,
      clip,
      start: round(start),
      end: round(start + duration),
      duration: round(duration),
      fadeIn: round(fadeIn),
      fadeOut: round(fadeOut),
    };
  });
}

export interface ShotForTimeline {
  id: string;
  order_index: number;
  status: string;
  prompt: string;
  duration_seconds: number;
  timeline_duration_seconds?: number | null;
  generation_id: string | null;
  scene_number?: number | null;
}

export interface TimelineFromShotsOptions {
  existing?: EditorTimelineV2 | null;
  aspectRatio?: string | null;
  idFor?: (shot: ShotForTimeline) => string;
}

/**
 * The core product requirement: a generated project opens with its existing
 * clips, not an empty timeline.
 *
 * - An existing v2 document is kept exactly as authored (including layers and
 *   trims) and only receives clips for newly generated shots it has never seen.
 * - Shots without a selected generation are skipped; there is no media to edit
 *   yet, and the renderer would reject the clip as locked.
 * - `duration` is the full source length and `trimEnd` carries the gap between
 *   the requested duration and the planned timeline duration, matching the
 *   legacy editor and `render_manifest_builder`'s source/trim semantics.
 */
export function timelineFromShots(
  shots: ShotForTimeline[],
  options: TimelineFromShotsOptions = {},
): EditorTimelineV2 {
  const { existing = null, idFor = (shot) => `clip-${shot.id}` } = options;
  const aspectRatio = coerceAspectRatio(options.aspectRatio);
  const base: EditorTimelineV2 = existing
    ? {
        ...existing,
        clips: existing.clips.map((clip) => ({ ...clip })),
        textLayers: existing.textLayers.map((layer) => ({ ...layer })),
        audioLayers: existing.audioLayers.map((layer) => ({ ...layer })),
        assetLayers: existing.assetLayers.map((layer) => ({ ...layer })),
        captions: { ...existing.captions },
      }
    : {
        version: 2,
        revision: 0,
        clips: [],
        textLayers: [],
        audioLayers: [],
        assetLayers: [],
        captions: { enabled: true },
        aspectRatio,
        zoom: 1,
        selectedId: null,
      };

  const knownShotIds = new Set(base.clips.map((clip) => clip.shotId));
  const ordered = [...shots].sort((a, b) => a.order_index - b.order_index);
  let nextIndex = base.clips.length;
  for (const shot of ordered) {
    if (!shot.generation_id || knownShotIds.has(shot.id)) continue;
    const source = Math.max(0.5, Number(shot.duration_seconds) || 5);
    const planned = Math.max(
      0.5,
      Math.min(
        source,
        Number(shot.timeline_duration_seconds ?? source) || source,
      ),
    );
    base.clips.push({
      id: idFor(shot),
      shotId: shot.id,
      title:
        shot.scene_number != null
          ? `Scene ${shot.scene_number}`
          : `Clip ${nextIndex + 1}`,
      prompt: shot.prompt,
      duration: round(source),
      trimStart: 0,
      trimEnd: round(Math.max(0, source - planned)),
      transition: "none",
      transitionDuration: DEFAULT_FADE_SECONDS,
      volume: 100,
      muted: false,
      generationId: shot.generation_id,
    });
    knownShotIds.add(shot.id);
    nextIndex += 1;
  }

  base.selectedId = base.selectedId ?? base.clips[0]?.id ?? null;
  return base;
}

/** Project aspect ratios are stored as strings; unknown values fall back. */
export function coerceAspectRatio(value: string | null | undefined): AspectRatio {
  return typeof value === "string" &&
    ASPECT_RATIOS.has(value as AspectRatio)
    ? (value as AspectRatio)
    : "16:9";
}

/** Mirrors the backend render-job active statuses. */
export function isRenderJobActive(status: string | null | undefined) {
  return (
    status === "queued" ||
    status === "preparing" ||
    status === "rendering" ||
    status === "uploading"
  );
}

export function formatTimecode(seconds: number): string {
  const safe = Number.isFinite(seconds) ? Math.max(0, seconds) : 0;
  const minutes = Math.floor(safe / 60);
  const remainder = Math.floor(safe % 60);
  return `${minutes.toString().padStart(2, "0")}:${remainder
    .toString()
    .padStart(2, "0")}`;
}

/** Total seconds any timeline layer needs; used to block >3600 s previews. */
export function latestLayerEnd(timeline: EditorTimelineV2): number {
  const ends = [
    timelineDuration(timeline),
    ...timeline.textLayers.map((layer) => layer.start + layer.duration),
    ...timeline.audioLayers.map((layer) => layer.start + layer.duration),
    ...timeline.assetLayers.map((layer) => layer.start + layer.duration),
  ];
  return round(Math.max(0, ...ends));
}

/** Default on-screen time for an inserted overlay, before the user trims it. */
export const DEFAULT_ASSET_LAYER_SECONDS = 5;
const MIN_ASSET_LAYER_SECONDS = 0.5;

/**
 * Keep an overlay inside the video and inside the renderer's limits.
 *
 * The renderer draws overlays by absolute start/end, so a layer that begins
 * past the last clip would simply never appear; clamping happens here (pure,
 * unit-tested) instead of only in the dialog that inserted it.
 */
export function clampAssetLayerTiming(
  layer: EditorAssetLayerV2,
  videoDuration: number,
): EditorAssetLayerV2 {
  const limit = Math.max(MIN_ASSET_LAYER_SECONDS, videoDuration);
  const start = clamp(round(layer.start), 0, Math.max(0, limit - MIN_ASSET_LAYER_SECONDS));
  const duration = round(
    clamp(
      round(layer.duration),
      MIN_ASSET_LAYER_SECONDS,
      Math.max(MIN_ASSET_LAYER_SECONDS, limit - start),
    ),
  );
  return {
    ...layer,
    start,
    duration,
    opacity: clamp(round(layer.opacity * 100) / 100, 0, 1),
  };
}

/** Minimum audio layer length; mirrors the editor's "Length (s)" input. */
const MIN_AUDIO_LAYER_SECONDS = 0.1;
const MAX_AUDIO_LAYER_SECONDS = 600;

/**
 * Keep an audio layer inside the video and inside the save validator's rules.
 *
 * Two defects motivated this helper. First, the renderer discards any track
 * whose `start` is at or past the last frame (`compose_audio_timeline`), so a
 * start past the end vanished silently. Second, `fadeIn + fadeOut > duration`
 * is rejected by the backend timeline validator, so independent fade inputs
 * could make the whole autosave fail. Both are normalised here, in a pure
 * function, instead of only inside the number inputs.
 *
 * Duration is deliberately *not* clipped to the remaining video: the renderer
 * already trims every track to the video duration, and shortening a music bed
 * that spans the end would be a silent behaviour change.
 */
export function clampAudioLayerTiming(
  layer: EditorAudioLayerV2,
  videoDuration: number,
): EditorAudioLayerV2 {
  const total = Number.isFinite(videoDuration) ? Math.max(0, videoDuration) : 0;
  const latestStart = Math.max(0, total - MIN_AUDIO_LAYER_SECONDS);
  const rawStart = Number.isFinite(layer.start) ? layer.start : 0;
  const rawDuration = Number.isFinite(layer.duration)
    ? layer.duration
    : MIN_AUDIO_LAYER_SECONDS;
  const start = round(clamp(rawStart, 0, latestStart));
  const duration = round(
    clamp(rawDuration, MIN_AUDIO_LAYER_SECONDS, MAX_AUDIO_LAYER_SECONDS),
  );
  const fadeIn = round(
    clamp(Number.isFinite(layer.fadeIn) ? (layer.fadeIn ?? 0) : 0, 0, duration),
  );
  // fadeIn keeps its value; fadeOut absorbs the remaining budget so the pair
  // can never exceed the layer, which the server rejects outright.
  const fadeOut = round(
    clamp(
      Number.isFinite(layer.fadeOut) ? (layer.fadeOut ?? 0) : 0,
      0,
      duration - fadeIn,
    ),
  );
  return {
    ...layer,
    start,
    duration,
    volume: clamp(Number.isFinite(layer.volume) ? layer.volume : 80, 0, 100),
    fadeIn,
    fadeOut,
  };
}

/** Append an overlay (top of the stack) and keep it within the video. */
export function insertAssetLayer(
  layers: EditorAssetLayerV2[],
  layer: EditorAssetLayerV2,
  videoDuration: number,
): EditorAssetLayerV2[] {
  return [...layers, clampAssetLayerTiming(layer, videoDuration)];
}

/** Patch one overlay, re-clamping timing; unknown ids are a no-op. */
export function patchAssetLayer(
  layers: EditorAssetLayerV2[],
  id: string,
  patch: Partial<EditorAssetLayerV2>,
  videoDuration: number,
): EditorAssetLayerV2[] {
  return layers.map((layer) =>
    layer.id === id
      ? clampAssetLayerTiming({ ...layer, ...patch, id: layer.id }, videoDuration)
      : layer,
  );
}

export function removeAssetLayer(
  layers: EditorAssetLayerV2[],
  id: string,
): EditorAssetLayerV2[] {
  return layers.filter((layer) => layer.id !== id);
}

/**
 * Move an overlay in the draw order. Later entries are drawn on top, matching
 * the renderer's canonical layer order, so this is the honest "bring forward"
 * / "send backward" control rather than a cosmetic list reorder.
 */
export function moveAssetLayer(
  layers: EditorAssetLayerV2[],
  id: string,
  direction: -1 | 1,
): EditorAssetLayerV2[] {
  const index = layers.findIndex((layer) => layer.id === id);
  const target = index + direction;
  if (index < 0 || target < 0 || target >= layers.length) return layers;
  const next = [...layers];
  const [moved] = next.splice(index, 1);
  if (!moved) return layers;
  next.splice(target, 0, moved);
  return next;
}

/**
 * Build a music layer for a brand kit's `default_music_s3_key`.
 *
 * The editor never stores an object key: the backend validates the layer's
 * `brandkit:{kitId}:music` reference against kits the user owns and resolves
 * the key at render time, so a kit deleted later fails validation loudly
 * instead of rendering someone else's audio.
 */
export function brandKitMusicLayer(
  kit: { id: string; name: string },
  options: { id: string; playhead: number; totalDuration: number },
): EditorAudioLayerV2 {
  const total = Number.isFinite(options.totalDuration)
    ? Math.max(0, options.totalDuration)
    : 0;
  const start = round(clamp(options.playhead, 0, Math.max(0, total - 0.1)));
  return {
    id: options.id,
    name: kit.name,
    assetId: `brandkit:${kit.id}:music`,
    source: "brand_kit",
    start,
    duration: round(clamp(total - start, 0.1, 600)),
    volume: 80,
    kind: "music",
    // The kit's track length is unknown without probing the object, so the bed
    // loops instead of stopping partway through the video.
    loop: true,
    fadeIn: 0,
    fadeOut: 0,
    muted: false,
  };
}

/**
 * Build an `sfx` layer for a curated catalog sound (`lib_sfx_*`).
 *
 * Unlike brand-kit music, a short effect keeps its own length instead of
 * looping: a 0.4 s whoosh repeated for the whole video is noise, and the
 * manifest already records the real duration. The layer is clipped to whatever
 * is left of the video so it can never end past the last frame.
 *
 * The reference stays the asset id — never an object key — so the backend
 * revalidates the catalog entry (and premium entitlement) at save and render.
 */
export function catalogSfxLayer(
  asset: { id: string; title: string; durationSeconds: number | null },
  options: { id: string; playhead: number; totalDuration: number },
): EditorAudioLayerV2 {
  const total = Number.isFinite(options.totalDuration)
    ? Math.max(0, options.totalDuration)
    : 0;
  const start = round(clamp(options.playhead, 0, Math.max(0, total - 0.1)));
  const remaining = Math.max(0, total - start);
  const natural =
    asset.durationSeconds && asset.durationSeconds > 0
      ? asset.durationSeconds
      : DEFAULT_ASSET_LAYER_SECONDS;
  return {
    id: options.id,
    name: asset.title,
    assetId: asset.id,
    source: "library",
    start,
    duration: round(clamp(Math.min(natural, remaining || natural), 0.1, 600)),
    volume: 80,
    kind: "sfx",
    loop: false,
    fadeIn: 0,
    fadeOut: 0,
    muted: false,
  };
}

function normalizeClip(raw: unknown, index: number): EditorClipV2 {
  if (!isRecord(raw))
    throw new TimelineModelError(`clips.${index}`, "must be an object");
  const rawTransition = raw.transition;
  const transition: TransitionKind =
    rawTransition === "fade"
      ? "fade"
      : typeof rawTransition === "string" &&
          LEGACY_TRANSITIONS.has(rawTransition)
        ? "none"
        : "none";
  const clip: EditorClipV2 = {
    id: requireString(raw.id, `clips.${index}.id`),
    shotId: requireString(raw.shotId, `clips.${index}.shotId`),
    title: typeof raw.title === "string" ? raw.title : "",
    prompt: typeof raw.prompt === "string" ? raw.prompt : "",
    duration: requireNumber(raw.duration, `clips.${index}.duration`),
    trimStart: Math.max(0, optionalNumber(raw.trimStart, 0)),
    trimEnd: Math.max(0, optionalNumber(raw.trimEnd, 0)),
    transition,
    volume: clamp(optionalNumber(raw.volume, 100), 0, 100),
    muted: optionalBoolean(raw.muted, false),
  };
  if (transition === "fade") {
    clip.transitionDuration = clamp(
      optionalNumber(raw.transitionDuration, DEFAULT_FADE_SECONDS),
      0,
      MAX_FADE_SECONDS,
    );
  }
  const generationId = optionalString(raw.generationId);
  if (generationId) clip.generationId = generationId;
  clipOutputDuration(clip);
  return clip;
}

function normalizeTextLayer(raw: unknown, index: number): EditorTextLayerV2 {
  if (!isRecord(raw))
    throw new TimelineModelError(`textLayers.${index}`, "must be an object");
  const style: TextStyle =
    raw.style === "title" || raw.style === "label" || raw.style === "caption"
      ? raw.style
      : "caption";
  const rawPosition = raw.position;
  const position: TextPosition =
    typeof rawPosition === "string" &&
    TEXT_POSITIONS.has(rawPosition as TextPosition)
      ? (rawPosition as TextPosition)
      : DEFAULT_TEXT_POSITION[style];
  const rawSize = raw.size;
  const size: SizePreset =
    typeof rawSize === "string" && SIZES.has(rawSize as SizePreset)
      ? (rawSize as SizePreset)
      : "md";
  return {
    id: requireString(raw.id, `textLayers.${index}.id`),
    text: typeof raw.text === "string" ? raw.text.slice(0, 500) : "",
    start: Math.max(0, optionalNumber(raw.start, 0)),
    duration: Math.max(0.001, optionalNumber(raw.duration, 3)),
    style,
    position,
    size,
  };
}

function inferAudioSource(raw: unknown, assetId: string | null): AudioSource {
  if (raw === "upload" || raw === "brand_kit" || raw === "library") return raw;
  if (assetId?.startsWith("brandkit:")) return "brand_kit";
  if (assetId?.startsWith("library:")) return "library";
  return "upload";
}

function normalizeAudioLayer(raw: unknown, index: number): EditorAudioLayerV2 {
  if (!isRecord(raw))
    throw new TimelineModelError(`audioLayers.${index}`, "must be an object");
  const assetId = optionalString(raw.assetId);
  const kind = raw.kind === "voice" || raw.kind === "sfx" ? raw.kind : "music";
  return {
    id: requireString(raw.id, `audioLayers.${index}.id`),
    name: typeof raw.name === "string" ? raw.name : "",
    assetId,
    source: inferAudioSource(raw.source, assetId),
    start: Math.max(0, optionalNumber(raw.start, 0)),
    duration: Math.max(0.001, optionalNumber(raw.duration, 1)),
    volume: clamp(optionalNumber(raw.volume, 80), 0, 100),
    kind,
    loop: optionalBoolean(raw.loop, false),
    fadeIn: Math.max(0, optionalNumber(raw.fadeIn, 0)),
    fadeOut: Math.max(0, optionalNumber(raw.fadeOut, 0)),
    muted: optionalBoolean(raw.muted, false),
  };
}

function normalizeAssetLayer(raw: unknown, index: number): EditorAssetLayerV2 {
  if (!isRecord(raw))
    throw new TimelineModelError(`assetLayers.${index}`, "must be an object");
  const rawPosition = raw.position;
  const position: OverlayPosition =
    typeof rawPosition === "string" &&
    POSITIONS.has(rawPosition as OverlayPosition)
      ? (rawPosition as OverlayPosition)
      : "bottom_right";
  const rawSize = raw.size;
  const size: SizePreset =
    typeof rawSize === "string" && SIZES.has(rawSize as SizePreset)
      ? (rawSize as SizePreset)
      : "md";
  return {
    id: requireString(raw.id, `assetLayers.${index}.id`),
    assetId: requireString(raw.assetId, `assetLayers.${index}.assetId`),
    catalogVersion: optionalString(raw.catalogVersion),
    start: Math.max(0, optionalNumber(raw.start, 0)),
    duration: Math.max(0.001, optionalNumber(raw.duration, 3)),
    position,
    size,
    opacity: clamp(optionalNumber(raw.opacity, 1), 0, 1),
    text: typeof raw.text === "string" ? raw.text.slice(0, 120) : null,
  };
}

function requireArray(value: unknown, path: string): unknown[] {
  if (!Array.isArray(value))
    throw new TimelineModelError(path, "must be an array");
  return value;
}

/**
 * Upgrade v1 -> v2 (and defensively normalise v2). Throws TimelineModelError
 * with a path for malformed input; a v1 document is never returned as v1.
 */
export function normalizeTimeline(raw: unknown): EditorTimelineV2 {
  if (!isRecord(raw))
    throw new TimelineModelError("timeline", "must be an object");
  if (raw.version !== 1 && raw.version !== 2) {
    throw new TimelineModelError("version", "must be 1 or 2");
  }

  const clips = requireArray(raw.clips, "clips").map(normalizeClip);
  const textLayers = requireArray(raw.textLayers, "textLayers").map(
    normalizeTextLayer,
  );
  const audioLayers = requireArray(raw.audioLayers, "audioLayers").map(
    normalizeAudioLayer,
  );
  const assetLayers =
    raw.assetLayers === undefined
      ? []
      : requireArray(raw.assetLayers, "assetLayers").map(normalizeAssetLayer);

  if (clips.length > MAX_CLIPS)
    throw new TimelineModelError("clips", `may contain at most ${MAX_CLIPS}`);
  if (textLayers.length > MAX_TEXT_LAYERS) {
    throw new TimelineModelError(
      "textLayers",
      `may contain at most ${MAX_TEXT_LAYERS}`,
    );
  }
  if (audioLayers.length > MAX_AUDIO_LAYERS) {
    throw new TimelineModelError(
      "audioLayers",
      `may contain at most ${MAX_AUDIO_LAYERS}`,
    );
  }
  if (assetLayers.length > MAX_ASSET_LAYERS) {
    throw new TimelineModelError(
      "assetLayers",
      `may contain at most ${MAX_ASSET_LAYERS}`,
    );
  }

  const rawCaptions = isRecord(raw.captions) ? raw.captions : {};
  const aspectRatio: AspectRatio =
    typeof raw.aspectRatio === "string" &&
    ASPECT_RATIOS.has(raw.aspectRatio as AspectRatio)
      ? (raw.aspectRatio as AspectRatio)
      : "16:9";
  const revision =
    typeof raw.revision === "number" &&
    Number.isInteger(raw.revision) &&
    raw.revision >= 0
      ? raw.revision
      : 0;

  return {
    version: 2,
    revision,
    catalogVersion: optionalString(raw.catalogVersion),
    clips,
    textLayers,
    audioLayers,
    assetLayers,
    captions: { enabled: optionalBoolean(rawCaptions.enabled, true) },
    aspectRatio,
    zoom: clamp(optionalNumber(raw.zoom, 1), 0.25, 4),
    selectedId: optionalString(raw.selectedId),
  };
}

/** Server-side staleness rules, mirrored for the render panel label. */
export function renderStaleReasons(
  latestMaster: RenderSummary | null,
  timelineRevision: number,
  shotVersions: Record<string, string | null>,
): StaleReason[] {
  if (latestMaster?.status !== "completed") return ["never_rendered"];
  const reasons: StaleReason[] = [];
  if (latestMaster.timeline_revision !== timelineRevision)
    reasons.push("timeline_edited");
  const rendered = latestMaster.shot_versions ?? {};
  const renderedKeys = Object.keys(rendered);
  const currentKeys = Object.keys(shotVersions);
  const sameVersions =
    renderedKeys.length === currentKeys.length &&
    currentKeys.every(
      (key) => (rendered[key] ?? null) === (shotVersions[key] ?? null),
    );
  if (!sameVersions) reasons.push("shot_regenerated");
  return reasons;
}

export function isRenderStale(
  latestMaster: RenderSummary | null,
  timelineRevision: number,
  shotVersions: Record<string, string | null>,
): boolean {
  return (
    renderStaleReasons(latestMaster, timelineRevision, shotVersions).length > 0
  );
}

/** Preview cap; the UI must label truncation rather than hide it. */
export function previewTruncation(
  requestedSeconds: number,
  maxSeconds: number,
): { truncated: boolean; duration: number } {
  return {
    truncated: requestedSeconds > maxSeconds + 1e-9,
    duration: round(Math.min(Math.max(requestedSeconds, 0), maxSeconds)),
  };
}

export function serializeTimeline(timeline: EditorTimelineV2): string {
  const json = JSON.stringify(timeline);
  if (new TextEncoder().encode(json).length > MAX_TIMELINE_BYTES) {
    throw new TimelineModelError("timeline", "must be 500 KB or smaller");
  }
  return json;
}

export function nextRevision(current: number): number {
  return Number.isInteger(current) && current >= 0 ? current + 1 : 1;
}
