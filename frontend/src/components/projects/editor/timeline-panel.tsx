"use client";

import {
  ArrowLeft,
  ArrowRight,
  Film,
  Lock,
  Pause,
  Play,
  Scissors,
  Trash2,
} from "lucide-react";
import { useMemo, useRef } from "react";
import { Button } from "~/components/ui/button";
import { cn } from "~/lib/utils";
import type { EditorTimelineV2 } from "./types";
import { clipWindows, formatTimecode, timelineDuration } from "./timeline-model";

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
}

const BASE_PX_PER_SECOND = 44;

function rulerStep(zoom: number): number {
  if (zoom >= 2) return 1;
  if (zoom >= 1.2) return 2;
  if (zoom >= 0.7) return 5;
  return 10;
}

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
}: TimelinePanelProps) {
  const pxPerSecond = BASE_PX_PER_SECOND * zoom;
  const duration = timelineDuration(timeline);
  const windows = useMemo(() => clipWindows(timeline.clips), [timeline.clips]);
  const trackWidth = Math.max(640, Math.ceil((duration + 2) * pxPerSecond));
  const step = rulerStep(zoom);
  const ticks: number[] = [];
  for (let second = 0; second <= duration + 1; second += step) ticks.push(second);

  const dragRef = useRef<{
    id: string;
    edge: "start" | "end";
    startX: number;
    trimStart: number;
    trimEnd: number;
    sourceDuration: number;
  } | null>(null);
  const draggedIdRef = useRef<string | null>(null);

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
    const clip = timeline.clips.find((item) => item.id === clipId);
    if (!clip) return;
    dragRef.current = {
      id: clipId,
      edge,
      startX: event.clientX,
      trimStart: clip.trimStart,
      trimEnd: clip.trimEnd,
      sourceDuration: clip.duration,
    };

    function onMove(event: PointerEvent) {
      const state = dragRef.current;
      if (!state) return;
      const delta = (event.clientX - state.startX) / pxPerSecond;
      const minimumVisible = 0.2;
      if (state.edge === "start") {
        const max = Math.max(
          0,
          state.sourceDuration - state.trimEnd - minimumVisible,
        );
        onTrim(state.id, {
          trimStart: Math.max(0, Math.min(max, state.trimStart + delta)),
        });
      } else {
        const max = Math.max(
          0,
          state.sourceDuration - state.trimStart - minimumVisible,
        );
        onTrim(state.id, {
          trimEnd: Math.max(0, Math.min(max, state.trimEnd - delta)),
        });
      }
    }

    function onUp() {
      dragRef.current = null;
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
    }

    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
  }

  return (
    <section
      className="rounded-xl border bg-card"
      aria-label="Timeline"
      data-testid="timeline-panel"
    >
      <div className="flex flex-wrap items-center justify-between gap-2 border-b px-3 py-2">
        <div className="flex items-center gap-2">
          <Button
            size="icon-sm"
            variant="outline"
            onClick={onTogglePlay}
            aria-label={playing ? "Pause preview" : "Play preview"}
          >
            {playing ? <Pause /> : <Play />}
          </Button>
          <span className="font-mono text-xs tabular-nums text-muted-foreground">
            {formatTimecode(playhead)} / {formatTimecode(duration)}
          </span>
          <span className="text-muted-foreground hidden text-xs sm:inline">
            {timeline.clips.length} clip
            {timeline.clips.length === 1 ? "" : "s"}
          </span>
        </div>
        <label className="flex items-center gap-2 text-xs text-muted-foreground">
          Zoom
          <input
            type="range"
            min={0.4}
            max={3}
            step={0.1}
            value={zoom}
            onChange={(event) => onZoom(Number(event.target.value))}
            className="accent-foreground w-24"
            aria-label="Timeline zoom"
          />
        </label>
      </div>

      <div className="overflow-x-auto p-3">
        <div
          className="relative"
          style={{ width: trackWidth, minWidth: "100%" }}
        >
          <div
            className="relative h-6 cursor-pointer select-none border-b"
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
                className="absolute top-0 h-full border-l border-border/60"
                style={{ left: second * pxPerSecond }}
              >
                <span className="text-muted-foreground absolute left-1 top-0 text-[10px] tabular-nums">
                  {formatTimecode(second)}
                </span>
              </div>
            ))}
          </div>

          <div
            className="relative mt-1 h-24"
            onPointerDown={scrubFromEvent}
            role="presentation"
          >
            <div className="absolute inset-x-0 top-10 h-px bg-border" />
            {windows.map((window) => {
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
                  onKeyDown={(event) => {
                    if (event.key === "Enter" || event.key === " ") {
                      event.preventDefault();
                      onSelect(window.clip.id);
                    }
                  }}
                  role="button"
                  tabIndex={0}
                  aria-label={`${window.clip.title || window.clip.shotId}, ${formatTimecode(
                    window.duration,
                  )}${isLocked ? ", clip not ready" : ""}`}
                  aria-pressed={isSelected}
                  data-testid={`timeline-clip-${window.clip.id}`}
                  className={cn(
                    "group absolute top-0 flex h-20 cursor-grab flex-col justify-between overflow-hidden rounded-lg border bg-muted/40 text-left transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
                    isSelected
                      ? "border-foreground ring-1 ring-foreground"
                      : "border-border hover:border-foreground/50",
                    isLocked && "opacity-70",
                  )}
                  style={{
                    left: window.start * pxPerSecond + 1,
                    width: Math.max(26, window.duration * pxPerSecond - 2),
                    backgroundImage: thumbnail
                      ? `linear-gradient(to top, rgba(0,0,0,0.72), rgba(0,0,0,0.18)), url("${thumbnail}")`
                      : undefined,
                    backgroundSize: "cover",
                    backgroundPosition: "center",
                  }}
                >
                  <div className="flex w-full items-center gap-1 bg-background/70 px-1.5 py-1 backdrop-blur-sm">
                    {isLocked ? (
                      <Lock className="size-3 shrink-0" aria-hidden />
                    ) : (
                      <Film className="size-3 shrink-0" aria-hidden />
                    )}
                    <span className="truncate text-[11px] font-medium">
                      {window.clip.title || "Clip"}
                    </span>
                  </div>
                  <div className="flex w-full items-center justify-between bg-background/70 px-1.5 py-0.5 backdrop-blur-sm">
                    <span className="text-muted-foreground truncate text-[10px] tabular-nums">
                      {window.duration.toFixed(2)}s
                      {window.clip.transition === "fade"
                        ? ` · fade ${(
                            window.clip.transitionDuration ?? 0.3
                          ).toFixed(2)}s`
                        : ""}
                    </span>
                    <span className="hidden items-center gap-0.5 group-hover:flex group-focus-within:flex">
                      <button
                        type="button"
                        className="hover:bg-muted rounded p-0.5"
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
                        className="hover:bg-muted rounded p-0.5"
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
                        className="hover:bg-muted rounded p-0.5"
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
                        className="hover:bg-muted rounded p-0.5"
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
                    aria-label="Trim clip start"
                    className="absolute inset-y-0 left-0 w-2 cursor-ew-resize bg-foreground/0 hover:bg-foreground/30"
                    onPointerDown={(event) =>
                      beginTrim(event, window.clip.id, "start")
                    }
                    onClick={(event) => event.stopPropagation()}
                  />
                  <button
                    type="button"
                    aria-label="Trim clip end"
                    className="absolute inset-y-0 right-0 w-2 cursor-ew-resize bg-foreground/0 hover:bg-foreground/30"
                    onPointerDown={(event) =>
                      beginTrim(event, window.clip.id, "end")
                    }
                    onClick={(event) => event.stopPropagation()}
                  />
                </div>
              );
            })}

            <div
              className="pointer-events-none absolute inset-y-0 z-10 w-px bg-foreground"
              style={{ left: Math.min(playhead, duration) * pxPerSecond }}
              aria-hidden
            >
              <span className="absolute -top-1 -left-1 size-2 rounded-full bg-foreground" />
            </div>
          </div>
        </div>
      </div>
      <p className="text-muted-foreground border-t px-3 py-2 text-[11px]">
        Drag clips to reorder, drag an edge to trim, or use the clip actions.
        Changes save automatically.
      </p>
    </section>
  );
}
