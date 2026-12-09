/**
 * V1 editor timeline contract (Phase 0).
 *
 * The server (`backend/app/services/editor/timeline.py`) is authoritative.
 * These types mirror its v2 document and the camelCase JSON it persists, so
 * the editor, autosave, and render snapshot use one shape. v1 is kept as a
 * separate type because existing projects still load it; `normalizeTimeline`
 * upgrades it in memory without writing v1 back.
 */

export type TransitionKind = "none" | "fade";
export type OverlayPosition =
  | "top_left"
  | "top_right"
  | "bottom_left"
  | "bottom_right";
export type TextPosition =
  | OverlayPosition
  | "center"
  | "top_center"
  | "bottom_center";
export type SizePreset = "sm" | "md" | "lg";
export type TextStyle = "title" | "caption" | "label";
export type AudioKind = "music" | "voice" | "sfx";
export type AudioSource = "upload" | "brand_kit" | "library";
export type AspectRatio = "16:9" | "9:16" | "1:1" | "4:5";

export interface EditorClipV2 {
  id: string;
  shotId: string;
  title: string;
  prompt: string;
  /** Full source duration before trims. */
  duration: number;
  trimStart: number;
  trimEnd: number;
  transition: TransitionKind;
  /** 0..0.5, default 0.3. */
  transitionDuration?: number;
  volume: number;
  muted: boolean;
  generationId?: string | null;
}

export interface EditorTextLayerV2 {
  id: string;
  text: string;
  start: number;
  duration: number;
  style: TextStyle;
  position?: TextPosition;
  size?: SizePreset;
}

export interface EditorAudioLayerV2 {
  id: string;
  name: string;
  assetId: string | null;
  source: AudioSource;
  start: number;
  duration: number;
  volume: number;
  kind: AudioKind;
  loop?: boolean;
  fadeIn?: number;
  fadeOut?: number;
  muted?: boolean;
}

export interface EditorAssetLayerV2 {
  id: string;
  /** Catalog id (`lib_*`), `brandkit:{kit}:{slot}`, or a project asset id. */
  assetId: string;
  catalogVersion?: string | null;
  start: number;
  duration: number;
  position: OverlayPosition;
  size: SizePreset;
  opacity: number;
  text?: string | null;
}

export interface EditorCaptions {
  enabled: boolean;
}

export interface EditorTimelineV2 {
  version: 2;
  /** Server-assigned, monotonic, starts at 1. */
  revision: number;
  catalogVersion?: string | null;
  clips: EditorClipV2[];
  textLayers: EditorTextLayerV2[];
  audioLayers: EditorAudioLayerV2[];
  assetLayers: EditorAssetLayerV2[];
  captions: EditorCaptions;
  aspectRatio: AspectRatio;
  zoom: number;
  selectedId: string | null;
}

export interface EditorClipV1 {
  id: string;
  shotId: string;
  title: string;
  prompt: string;
  duration: number;
  trimStart: number;
  trimEnd: number;
  transition: "none" | "fade" | "dissolve" | "wipe";
  volume: number;
  muted: boolean;
}

export interface EditorTimelineV1 {
  version: 1;
  clips: EditorClipV1[];
  textLayers: Array<{
    id: string;
    text: string;
    start: number;
    duration: number;
    style: TextStyle;
  }>;
  audioLayers: Array<{
    id: string;
    name: string;
    assetId: string | null;
    start: number;
    duration: number;
    volume: number;
    kind: AudioKind;
    loop?: boolean;
  }>;
  aspectRatio: AspectRatio;
  zoom: number;
  selectedId: string | null;
}

export type EditorTimelineDocument = EditorTimelineV1 | EditorTimelineV2;

export interface RenderSummary {
  id?: string;
  purpose: "master" | "preview";
  status:
    | "queued"
    | "preparing"
    | "rendering"
    | "uploading"
    | "completed"
    | "failed";
  timeline_revision: number | null;
  shot_versions: Record<string, string | null>;
  output_url?: string | null;
  duration_seconds?: number | null;
  completed_at?: string | null;
}

export interface TimelineSaveResponse {
  saved: boolean;
  revision: number;
  editor_timeline: EditorTimelineV2;
  rendered_revision: number | null;
}

export interface TimelineConflictResponse {
  code: "EDITOR_TIMELINE_CONFLICT";
  message: string;
  current_revision: number;
  current_timeline: EditorTimelineDocument | null;
}
