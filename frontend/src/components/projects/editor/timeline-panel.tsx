"use client";

import {
  ArrowLeft,
  ArrowRight,
  Film,
  Layers,
  Lock,
  Music2,
  Pause,
  Play,
  Scissors,
  Sparkles,
  Trash2,
  Type,
} from "lucide-react";
import Link from "next/link";
import { useEffect, useMemo, useRef } from "react";
import { Button } from "~/components/ui/button";
import { cn } from "~/lib/utils";
import type { EditorTimelineV2 } from "./types";
import {
  clipWindows,
  formatTimecode,
  timelineDuration,
} from "./timeline-model";
import { keyboardTrimDelta, trimPatchForDelta } from "./timeline-trim";

export interface ClipTrimPatch {
  trimStart?: number;
  trimEnd?: number;
}

export interface TimelinePanelProps {
  timeline: EditorTimelineV2;
  selectedId: string | null;
  playhead: number;
  playing: boolean;
  lockedShotIds: ReadonlySet<string>;
  shotThumbnails: Record<string, string | null>;
  onSelect: (id: string) => void;
  onScrub: (seconds: number) => void;
  onTogglePlay: () => void;
  onMove: (id: string, direction: -1 | 1) => void;
  onReorder: (id: string, targetIndex: number) => void;
  onTrim: (id: string, patch: ClipTrimPatch) => void;
  onSplit: (id: string) => void;
  onRemove: (id: string) => void;
  zoom: number;
  onZoom: (zoom: number) => void;
  /** Project id, used only for the empty-assembly link back to the storyboard. */
  projectId?: string;
}

const BASE_PX_PER_SECOND = 44;

function rulerStep(zoom: number): number {
  if (zoom >= 2) return 1;
  if (zoom >= 1.2) return 2;
  if (zoom >= 0.7) return 5;
  return 10;
}

type LaneKind = "clip" | "text" | "asset" | "audio" | "caption";

interface LaneLayer {
  id: string;
  label: string;
  detail: string;
  start: number;
  duration: number;
  kind: LaneKind;
}

interface Lane {
  id: string;
  role: string;
  layers: LaneLayer[];
}

/**
 * Multi-track assembly view (approved `multi_track_video_timeline_*` frames).
 *
 * Track ids mirror the frame grammar (V2 titles/overlays, V1 video, A1–A3 audio
 * by real layer kind, SUB captions) and every lane is built from the persisted
 * v2 timeline document: nothing is a decorative placeholder. Only the
 * genuinely empty lanes show the frame's empty-lane treatment.
 */
export function TimelinePanel({
  timeline,
  selectedId,
  playhead,
  playing,
  lockedShotIds,
  shotThumbnails,
  onSelect,
  onScrub,
  onTogglePlay,
  onMove,
  onReorder,
  onTrim,
  onSplit,
  onRemove,
  zoom,
  onZoom,
  projectId,
}: TimelinePanelProps) {
  const pxPerSecond = BASE_PX_PER_SECOND * zoom;
  const duration = timelineDuration(timeline);
  const windows = useMemo(() => clipWindows(timeline.clips), [timeline.clips]);
  const trackWidth = Math.max(640, Math.ceil((duration + 2) * pxPerSecond));
  const step = rulerStep(zoom);
  const ticks: number[] = [];
  for (let second = 0; second <= duration + 1; second += step)
    ticks.push(second);

  const lanes = useMemo<Lane[]>(() => {
    const audioByKind = (kind: string) =>
      timeline.audioLayers
        .filter((layer) => layer.kind === kind)
        .map<LaneLayer>((layer) => ({
          id: layer.id,
          label: layer.name || kind,
          detail: `${layer.duration.toFixed(1)}s · ${layer.volume}%`,
          start: layer.start,
          duration: layer.duration,
          kind: "audio",
        }));
    const overlayLayers: LaneLayer[] = [
      ...timeline.assetLayers.map<LaneLayer>((layer) => ({
        id: layer.id,
        label: layer.text?.trim() ?? "Overlay",
        detail: `${layer.position.replaceAll("_", " ")} · ${Math.round(layer.opacity * 100)}%`,
        start: layer.start,
        duration: layer.duration,
        kind: "asset",
      })),
      ...timeline.textLayers.map<LaneLayer>((layer) => ({
        id: layer.id,
        label: layer.text.trim() || "Text layer",
        detail: layer.style,
        start: layer.start,
        duration: layer.duration,
        kind: "text",
      })),
    ];
    const captions: LaneLayer[] = timeline.captions.enabled
      ? windows.map<LaneLayer>((window) => ({
          id: `caption-${window.clip.id}`,
          label: window.clip.title || "Scene",
          detail: "captioned",
          start: window.start,
          duration: window.duration,
          kind: "caption",
        }))
      : [];
    return [
      { id: "V2", role: "Titles / overlays", layers: overlayLayers },
      {
        id: "V1",
        role: "Video clips",
        layers: windows.map<LaneLayer>((window) => ({
          id: window.clip.id,
          label: window.clip.title || "Clip",
          detail: `${window.duration.toFixed(2)}s`,
          start: window.start,
          duration: window.duration,
          kind: "clip",
        })),
      },
      { id: "A1", role: "Dialogue / VO", layers: audioByKind("voice") },
      { id: "A2", role: "SFX", layers: audioByKind("sfx") },
      { id: "A3", role: "Music bed", layers: audioByKind("music") },
      { id: "SUB", role: "Captions", layers: captions },
    ];
  }, [timeline.audioLayers, timeline.assetLayers, timeline.textLayers, timeline.captions.enabled, windows]);

  const layerCount = lanes.reduce((total, lane) => total + lane.layers.length, 0);
  const isEmptyAssembly = timeline.clips.length === 0 && layerCount === 0;

  const dragRef = useRef<{
    id: string;
    edge: "start" | "end";
    startX: number;
    trimStart: number;
    trimEnd: number;
    sourceDuration: number;
    pointerId: number;
  } | null>(null);
  const draggedIdRef = useRef<string | null>(null);
  const trimCleanupRef = useRef<(() => void) | null>(null);

  useEffect(() => () => trimCleanupRef.current?.(), []);

  function scrubFromEvent(event: React.PointerEvent<HTMLDivElement>) {
    const rect = event.currentTarget.getBoundingClientRect();
    const seconds = (event.clientX - rect.left) / pxPerSecond;
    onScrub(Math.max(0, Math.min(duration, seconds)));
  }

  function beginTrim(
    event: React.PointerEvent<HTMLButtonElement>,
    clipId: string,
    edge: "start" | "end",
  ) {
    event.preventDefault();
    event.stopPropagation();
    trimCleanupRef.current?.();
    const clip = timeline.clips.find((item) => item.id === clipId);
    if (!clip) return;
    dragRef.current = {
      id: clipId,
      edge,
      startX: event.clientX,
      trimStart: clip.trimStart,
      trimEnd: clip.trimEnd,
      sourceDuration: clip.duration,
      pointerId: event.pointerId,
    };

    function onPointerMove(event: PointerEvent) {
      const state = dragRef.current;
      if (!state || event.pointerId !== state.pointerId) return;
      const delta = (event.clientX - state.startX) / pxPerSecond;
      onTrim(state.id, trimPatchForDelta({ ...state, deltaSeconds: delta }));
    }

    function cleanup(event?: PointerEvent) {
      if (
        event &&
        dragRef.current &&
        event.pointerId !== dragRef.current.pointerId
      ) {
        return;
      }
      dragRef.current = null;
      window.removeEventListener("pointermove", onPointerMove);
      window.removeEventListener("pointerup", cleanup);
      window.removeEventListener("pointercancel", cleanup);
      if (trimCleanupRef.current === cleanup) trimCleanupRef.current = null;
    }

    window.addEventListener("pointermove", onPointerMove);
    window.addEventListener("pointerup", cleanup);
    window.addEventListener("pointercancel", cleanup);
    trimCleanupRef.current = cleanup;
  }

  function handleTrimKeyDown(
    event: React.KeyboardEvent<HTMLButtonElement>,
    clipId: string,
    edge: "start" | "end",
  ) {
    const deltaSeconds = keyboardTrimDelta(event.key, event.shiftKey);
    if (deltaSeconds === null) return;
    event.preventDefault();
    event.stopPropagation();
    const clip = timeline.clips.find((item) => item.id === clipId);
    if (!clip) return;
    onTrim(
      clipId,
      trimPatchForDelta({
        edge,
        trimStart: clip.trimStart,
        trimEnd: clip.trimEnd,
        sourceDuration: clip.duration,
        deltaSeconds,
      }),
    );
  }

  return (
    <section
      className="studio-timeline"
      aria-label="Timeline"
      data-testid="timeline-panel"
    >
      <div className="studio-timeline-head">
        <div className="studio-timeline-transport">
          <Button
            size="icon-sm"
            variant="outline"
            onClick={onTogglePlay}
            aria-label={playing ? "Pause preview" : "Play preview"}
          >
            {playing ? <Pause /> : <Play />}
          </Button>
          <span className="studio-timeline-tc">
            {formatTimecode(playhead)} / {formatTimecode(duration)}
          </span>
          <span className="studio-timeline-count">
            {timeline.clips.length} clip{timeline.clips.length === 1 ? "" : "s"}
            <span aria-hidden="true"> · </span>
            {layerCount} layer{layerCount === 1 ? "" : "s"}
          </span>
        </div>
        <label className="studio-timeline-zoom">
          Zoom
          <input
            type="range"
            min={0.4}
            max={3}
            step={0.1}
            value={zoom}
            onChange={(event) => onZoom(Number(event.target.value))}
            aria-label="Timeline zoom"
          />
        </label>
      </div>

      <div className="studio-timeline-body">
        <div className="studio-timeline-headers" aria-hidden="true">
          <div className="studio-track-head is-ruler">TC</div>
          {lanes.map((lane) => (
            <div className="studio-track-head" key={lane.id}>
              <span className="studio-track-id">{lane.id}</span>
              <span className="studio-track-role">{lane.role}</span>
            </div>
          ))}
        </div>

        <div className="studio-timeline-scroll">
          <div className="relative" style={{ width: trackWidth, minWidth: "100%" }}>
            <div
              className="studio-timeline-ruler"
              onPointerDown={scrubFromEvent}
              role="slider"
              aria-label="Timeline playhead"
              aria-valuemin={0}
              aria-valuemax={Math.round(duration * 10) / 10}
              aria-valuenow={Math.round(playhead * 10) / 10}
              tabIndex={0}
              onKeyDown={(event) => {
                if (event.key === "ArrowRight") {
                  event.preventDefault();
                  onScrub(Math.min(duration, playhead + 0.5));
                } else if (event.key === "ArrowLeft") {
                  event.preventDefault();
                  onScrub(Math.max(0, playhead - 0.5));
                }
              }}
            >
              {ticks.map((second) => (
                <div
                  key={second}
                  className="studio-timeline-tick"
                  style={{ left: second * pxPerSecond }}
                >
                  <span>{formatTimecode(second)}</span>
                </div>
              ))}
            </div>

            {lanes.map((lane) => (
              <div
                className="studio-track-row"
                key={lane.id}
                data-testid={`timeline-lane-${lane.id}`}
              >
                {lane.id === "V1" && isEmptyAssembly ? (
                  <div className="studio-track-empty">
                    <Sparkles className="size-3.5" aria-hidden="true" />
                    <span>No clips in this assembly yet</span>
                    {projectId ? (
                      <Link href={`/projects/${projectId}`} className="studio-text-link">
                        Add shots
                      </Link>
                    ) : null}
                  </div>
                ) : null}
                {lane.layers.map((layer) => {
                  if (layer.kind === "clip") {
                    const window = windows.find(
                      (item) => item.clip.id === layer.id,
                    );
                    if (!window) return null;
                    return renderClip(window);
                  }
                  const isSelected = layer.id === selectedId;
                  return (
                    <button
                      key={layer.id}
                      type="button"
                      onClick={() => onSelect(layer.id)}
                      aria-pressed={isSelected}
                      data-testid={`timeline-layer-${layer.id}`}
                      className={cn(
                        "studio-layer-chip",
                        `is-${layer.kind}`,
                        isSelected && "is-selected",
                      )}
                      style={{
                        left: layer.start * pxPerSecond + 1,
                        width: Math.max(26, layer.duration * pxPerSecond - 2),
                      }}
                    >
                      {layer.kind === "text" ? (
                        <Type className="size-3 shrink-0" aria-hidden="true" />
                      ) : layer.kind === "audio" ? (
                        <Music2 className="size-3 shrink-0" aria-hidden="true" />
                      ) : layer.kind === "caption" ? (
                        <Layers className="size-3 shrink-0" aria-hidden="true" />
                      ) : (
                        <Layers className="size-3 shrink-0" aria-hidden="true" />
                      )}
                      <span className="studio-layer-label">{layer.label}</span>
                      <span className="studio-layer-detail">{layer.detail}</span>
                    </button>
                  );
                })}
              </div>
            ))}

            <div
              className="studio-timeline-playhead"
              style={{ left: Math.min(playhead, duration) * pxPerSecond }}
              aria-hidden="true"
            >
              <span />
            </div>
          </div>
        </div>
      </div>

      <p className="studio-timeline-foot">
        Drag clips to reorder or drag an edge to trim. Focus a trim edge and use
        ←/→ to adjust by 0.1 seconds, or Shift+←/→ for 1 second. Changes save
        automatically. Playhead {playhead.toFixed(2)}s of {duration.toFixed(2)}s.
      </p>
    </section>
  );

  function renderClip(window: ReturnType<typeof clipWindows>[number]) {
    const isSelected = window.clip.id === selectedId;
    const isLocked = lockedShotIds.has(window.clip.shotId);
    const thumbnail = shotThumbnails[window.clip.shotId];
    return (
      <div
        key={window.clip.id}
        draggable
        onDragStart={(event) => {
          draggedIdRef.current = window.clip.id;
          event.dataTransfer.effectAllowed = "move";
          event.dataTransfer.setData("text/plain", window.clip.id);
        }}
        onDragOver={(event) => {
          if (draggedIdRef.current) event.preventDefault();
        }}
        onDrop={(event) => {
          event.preventDefault();
          const dragged = draggedIdRef.current;
          draggedIdRef.current = null;
          if (dragged && dragged !== window.clip.id) {
            onReorder(dragged, window.index);
          }
        }}
        onDragEnd={() => {
          draggedIdRef.current = null;
        }}
        onClick={() => onSelect(window.clip.id)}
        role="group"
        aria-label={`Timeline clip ${window.clip.title || window.clip.shotId}, ${formatTimecode(
          window.duration,
        )}${isLocked ? ", clip not ready" : ""}`}
        data-testid={`timeline-clip-${window.clip.id}`}
        className={cn("studio-clip-chip", isSelected && "is-selected", isLocked && "is-locked")}
        style={{
          left: window.start * pxPerSecond + 1,
          width: Math.max(26, window.duration * pxPerSecond - 2),
          backgroundImage: thumbnail
            ? `linear-gradient(to top, rgba(0,0,0,0.72), rgba(0,0,0,0.18)), url("${thumbnail}")`
            : undefined,
        }}
      >
        <button
          type="button"
          className="sr-only focus:not-sr-only focus:absolute focus:top-1 focus:left-1 focus:z-20 focus:rounded focus:bg-background focus:px-2 focus:py-1 focus:text-xs"
          aria-pressed={isSelected}
          onClick={(event) => {
            event.stopPropagation();
            onSelect(window.clip.id);
          }}
        >
          Select {window.clip.title || window.clip.shotId}
        </button>
        <div className="studio-clip-top">
          {isLocked ? (
            <Lock className="size-3 shrink-0" aria-hidden="true" />
          ) : (
            <Film className="size-3 shrink-0" aria-hidden="true" />
          )}
          <span className="truncate">{window.clip.title || "Clip"}</span>
        </div>
        <div className="studio-clip-foot">
          <span className="tabular-nums">
            {window.duration.toFixed(2)}s
            {window.clip.transition === "fade"
              ? ` · fade ${(window.clip.transitionDuration ?? 0.3).toFixed(2)}s`
              : ""}
          </span>
          <span className="studio-clip-tools">
            <button
              type="button"
              aria-label="Move clip earlier"
              onClick={(event) => {
                event.stopPropagation();
                onMove(window.clip.id, -1);
              }}
            >
              <ArrowLeft className="size-3" />
            </button>
            <button
              type="button"
              aria-label="Move clip later"
              onClick={(event) => {
                event.stopPropagation();
                onMove(window.clip.id, 1);
              }}
            >
              <ArrowRight className="size-3" />
            </button>
            <button
              type="button"
              aria-label="Split clip at playhead"
              onClick={(event) => {
                event.stopPropagation();
                onSplit(window.clip.id);
              }}
            >
              <Scissors className="size-3" />
            </button>
            <button
              type="button"
              aria-label="Remove clip"
              onClick={(event) => {
                event.stopPropagation();
                onRemove(window.clip.id);
              }}
            >
              <Trash2 className="size-3" />
            </button>
          </span>
        </div>

        <button
          type="button"
          role="slider"
          aria-label="Trim clip start"
          aria-valuemin={0}
          aria-valuemax={Math.max(0, window.clip.duration - window.clip.trimEnd - 0.2)}
          aria-valuenow={window.clip.trimStart}
          aria-valuetext={`Start trim ${window.clip.trimStart.toFixed(1)} seconds`}
          className="studio-clip-trim is-start"
          onPointerDown={(event) => beginTrim(event, window.clip.id, "start")}
          onKeyDown={(event) => handleTrimKeyDown(event, window.clip.id, "start")}
          onClick={(event) => event.stopPropagation()}
        />
        <button
          type="button"
          role="slider"
          aria-label="Trim clip end"
          aria-valuemin={window.clip.trimStart + Math.min(0.2, window.clip.duration)}
          aria-valuemax={window.clip.duration}
          aria-valuenow={window.clip.duration - window.clip.trimEnd}
          aria-valuetext={`End trim ${(window.clip.duration - window.clip.trimEnd).toFixed(1)} seconds`}
          className="studio-clip-trim is-end"
          onPointerDown={(event) => beginTrim(event, window.clip.id, "end")}
          onKeyDown={(event) => handleTrimKeyDown(event, window.clip.id, "end")}
          onClick={(event) => event.stopPropagation()}
        />
      </div>
    );
  }
}
