"use client";

import { Maximize2, Pause, Play, Sparkles } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { Button } from "~/components/ui/button";
import type { EditorAsset } from "~/actions/projects";
import type { EditorRenderJob, Shot } from "~/actions/projects";
import { cn } from "~/lib/utils";
import type {
  EditorAudioLayerV2,
  EditorTextLayerV2,
  EditorTimelineV2,
  TextPosition,
} from "./types";
import { clipWindows, formatTimecode } from "./timeline-model";

export type PreviewMode = "approximate" | "rendered";

const TEXT_POSITION: Record<TextPosition, string> = {
  top_left: "top-[8%] left-[6%] items-start text-left",
  top_right: "top-[8%] right-[6%] items-end text-right",
  bottom_left: "bottom-[14%] left-[6%] items-start text-left",
  bottom_right: "bottom-[14%] right-[6%] items-end text-right",
  center: "top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 text-center",
  top_center: "top-[8%] left-1/2 -translate-x-1/2 text-center",
  bottom_center: "bottom-[14%] left-1/2 -translate-x-1/2 text-center",
};

const TEXT_SIZE = {
  sm: "text-sm sm:text-base",
  md: "text-base sm:text-xl",
  lg: "text-xl sm:text-3xl",
} as const;

// Overlays scale with the preview box, roughly matching the renderer's
// "fraction of frame height" sizing so the approximate preview and the FFmpeg
// output agree on how big an asset looks.
const ASSET_SIZE = {
  sm: "w-[16%]",
  md: "w-[26%]",
  lg: "w-[38%]",
} as const;

const TEXT_STYLE = {
  title: "font-semibold tracking-tight drop-shadow-lg",
  caption: "font-medium drop-shadow-lg",
  label: "text-xs font-medium uppercase tracking-wide drop-shadow-lg",
} as const;

const STATUS_LABEL_PREVIEW: Record<string, string> = {
  queued: "queued",
  preparing: "preparing",
  rendering: "still rendering",
  uploading: "uploading",
  completed: "completed",
  failed: "failed",
};

function clamp01(value: number) {
  return Math.max(0, Math.min(1, value));
}

function textVisible(layer: EditorTextLayerV2, playhead: number) {
  return playhead >= layer.start && playhead <= layer.start + layer.duration;
}

function audioGain(layer: EditorAudioLayerV2, playhead: number) {
  if (layer.muted) return 0;
  const offset = playhead - layer.start;
  if (offset < 0 || offset > layer.duration) return 0;
  let gain = Math.max(0, Math.min(1, layer.volume / 100));
  const fadeIn = layer.fadeIn ?? 0;
  const fadeOut = layer.fadeOut ?? 0;
  if (fadeIn > 0 && offset < fadeIn) gain *= clamp01(offset / fadeIn);
  if (fadeOut > 0 && offset > layer.duration - fadeOut) {
    gain *= clamp01((layer.duration - offset) / fadeOut);
  }
  return gain;
}

export interface PreviewCanvasProps {
  timeline: EditorTimelineV2;
  shots: Record<string, Shot>;
  assets: EditorAsset[];
  /** assetId -> playable/displayable URL (project upload or catalog media). */
  assetUrls?: Record<string, string>;
  /** assetId -> human label for the unavailable-overlay notice. */
  assetLabels?: Record<string, string>;
  playhead: number;
  playing: boolean;
  duration: number;
  mode: PreviewMode;
  onModeChange: (mode: PreviewMode) => void;
  onTogglePlay: () => void;
  onScrub: (seconds: number) => void;
  renderedPreview: EditorRenderJob | null;
  renderedPreviewStale: boolean;
  previewMaxSeconds: number;
}

export function PreviewCanvas({
  timeline,
  shots,
  assets,
  assetUrls = {},
  assetLabels = {},
  playhead,
  playing,
  duration,
  mode,
  onModeChange,
  onTogglePlay,
  onScrub,
  renderedPreview,
  renderedPreviewStale,
  previewMaxSeconds,
}: PreviewCanvasProps) {
  const [safeAreas, setSafeAreas] = useState(false);
  const windows = useMemo(() => clipWindows(timeline.clips), [timeline.clips]);
  const videoRefs = useRef<Record<string, HTMLVideoElement | null>>({});
  const audioRefs = useRef<Record<string, HTMLAudioElement | null>>({});
  const syncTick = Math.floor(playhead * 4);
  const assetById = useMemo(
    () => new Map(assets.map((asset) => [asset.id, asset])),
    [assets],
  );

  // A layer's playable source is either an uploaded project asset (which has
  // its own presigned preview URL) or a catalog/brand-kit reference resolved
  // by `assetUrls`. Catalog SFX used to be skipped here because they are not
  // project assets, so valid `lib_*` / `library:*` sounds were silent *and*
  // reported as unlinked.
  const audioSources = useMemo(() => {
    const sources: Record<string, string> = {};
    for (const layer of timeline.audioLayers) {
      const reference = layer.assetId ?? "";
      const asset = reference ? assetById.get(reference) : null;
      const src =
        asset?.preview_url ??
        (reference ? assetUrls[reference] : undefined) ??
        undefined;
      if (src) sources[layer.id] = src;
    }
    return sources;
  }, [timeline.audioLayers, assetById, assetUrls]);

  const visibleWindows = windows.filter(
    (window) =>
      playhead >= window.start - 0.05 && playhead <= window.end + 0.05,
  );
  const primaryWindow =
    visibleWindows[visibleWindows.length - 1] ?? windows[0] ?? null;

  function windowOpacity(index: number) {
    const window = windows[index];
    if (!window) return 0;
    if (playhead < window.start - 0.05 || playhead > window.end + 0.05) {
      return 0;
    }
    if (window.fadeIn > 0 && playhead < window.start + window.fadeIn) {
      return clamp01((playhead - window.start) / window.fadeIn);
    }
    if (window.fadeOut > 0 && playhead > window.end - window.fadeOut) {
      return clamp01((window.end - playhead) / window.fadeOut);
    }
    return 1;
  }

  // Keep the active clip's picture in step with the timeline clock. The clock
  // is authoritative (requestAnimationFrame in the workspace); video is only
  // nudged when it drifts, so playback stays smooth without becoming a fake
  // second timeline.
  useEffect(() => {
    const current = primaryWindow;
    for (const window of windows) {
      const video = videoRefs.current[window.clip.id];
      if (!video) continue;
      const isCurrent = current?.clip.id === window.clip.id;
      const target = Math.max(
        0,
        window.clip.trimStart + (playhead - window.start),
      );
      video.volume = window.clip.muted
        ? 0
        : Math.max(0, Math.min(1, window.clip.volume / 100));
      if (Math.abs(video.currentTime - target) > 0.35) {
        try {
          video.currentTime = target;
        } catch {
          // Metadata not ready yet; loadedmetadata will position it.
        }
      }
      if (playing && isCurrent) {
        void video.play().catch(() => undefined);
      } else {
        video.pause();
        if (!playing) {
          try {
            video.currentTime = target;
          } catch {
            // ignore
          }
        }
      }
    }
    for (const layer of timeline.audioLayers) {
      const audio = audioRefs.current[layer.id];
      if (!audio) continue;
      const gain = audioGain(layer, playhead);
      audio.volume = gain;
      const within =
        playhead >= layer.start && playhead <= layer.start + layer.duration;
      const target = Math.max(0, playhead - layer.start);
      if (Math.abs(audio.currentTime - target) > 0.45) {
        try {
          audio.currentTime = target;
        } catch {
          // ignore
        }
      }
      if (playing && within && gain > 0) {
        void audio.play().catch(() => undefined);
      } else {
        audio.pause();
      }
    }
    // syncTick deliberately throttles scrubbing updates to 4 Hz.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [playing, syncTick, primaryWindow?.clip.id, windows.length]);

  const unlinkedAudio = timeline.audioLayers.filter(
    (layer) => !audioSources[layer.id],
  );
  const aspect = timeline.aspectRatio.replace(":", " / ");

  return (
    <section className="rounded-xl border bg-card" aria-label="Preview">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b px-3 py-2">
        <div className="flex items-center gap-2">
          <Sparkles className="size-4 text-muted-foreground" aria-hidden />
          <h2 className="text-sm font-medium">Preview</h2>
          <span className="text-muted-foreground rounded-full border px-2 py-0.5 text-[10px] uppercase tracking-wide">
            approximate
          </span>
        </div>
        <div className="flex items-center gap-1">
          <Button
            size="xs"
            variant={mode === "approximate" ? "default" : "outline"}
            onClick={() => onModeChange("approximate")}
          >
            Edit preview
          </Button>
          <Button
            size="xs"
            variant={mode === "rendered" ? "default" : "outline"}
            disabled={!renderedPreview}
            onClick={() => onModeChange("rendered")}
            title={
              renderedPreview
                ? "Play the last rendered 420p preview"
                : "Render a preview first"
            }
          >
            Rendered 420p
          </Button>
        </div>
      </div>

      <div className="p-3">
        {mode === "rendered" && renderedPreview ? (
          <div className="space-y-2" data-testid="rendered-preview">
            <div
              className="overflow-hidden rounded-lg border bg-black"
              style={{ aspectRatio: aspect }}
            >
              {renderedPreview.output_url ? (
                <video
                  key={renderedPreview.id}
                  src={renderedPreview.output_url}
                  controls
                  playsInline
                  className="size-full"
                />
              ) : (
                <div className="text-muted-foreground grid size-full place-items-center text-xs">
                  The rendered preview is not available to download. Queue a
                  new preview.
                </div>
              )}
            </div>
            <p className="text-muted-foreground text-xs">
              Rendered preview · {STATUS_LABEL_PREVIEW[renderedPreview.status] ?? renderedPreview.status} ·{" "}
              {renderedPreview.duration_seconds != null
                ? `${renderedPreview.duration_seconds.toFixed(1)}s`
                : "duration pending"}
              {renderedPreview.truncated
                ? ` · truncated to the ${previewMaxSeconds}s preview cap`
                : ""}
            </p>
            {renderedPreviewStale && (
              <p className="text-amber-600 dark:text-amber-400 text-xs">
                This rendered preview was made before your latest edit. It is
                kept as a reference; queue a new preview to see the current
                timeline.
              </p>
            )}
          </div>
        ) : (
          <div className="space-y-2">
            <div
              className="relative isolate overflow-hidden rounded-lg border bg-black text-white"
              style={{ aspectRatio: aspect }}
              data-testid="preview-canvas"
            >
              {windows.map((window) => {
                const shot = shots[window.clip.shotId];
                const opacity = windowOpacity(window.index);
                return (
                  <div
                    key={window.clip.id}
                    className="pointer-events-none absolute inset-0"
                    style={{ opacity }}
                    aria-hidden={opacity === 0}
                  >
                    {shot?.preview_url ? (
                      <video
                        ref={(element) => {
                          videoRefs.current[window.clip.id] = element;
                        }}
                        src={shot.preview_url}
                        preload="metadata"
                        playsInline
                        muted={window.clip.muted}
                        className="size-full object-cover"
                        onLoadedMetadata={(event) => {
                          const target = Math.max(
                            0,
                            window.clip.trimStart +
                              (playhead - window.start),
                          );
                          try {
                            event.currentTarget.currentTime = target;
                          } catch {
                            // ignore
                          }
                        }}
                      />
                    ) : (
                      <div className="grid size-full place-items-center bg-neutral-900 p-4 text-center text-xs text-white/60">
                        {shot
                          ? `“${window.clip.title || "Clip"}” is ${
                              shot.status === "failed"
                                ? "failed to generate"
                                : "still generating"
                            }. Its media will appear here when it is ready.`
                          : "This clip no longer points at a shot in the project."}
                      </div>
                    )}
                  </div>
                );
              })}

              {timeline.textLayers
                .filter((layer) => textVisible(layer, playhead))
                .map((layer) => (
                  <div
                    key={layer.id}
                    className={cn(
                      "pointer-events-none absolute flex max-w-[88%] flex-col",
                      TEXT_POSITION[layer.position ?? "center"],
                    )}
                  >
                    <span
                      className={cn(
                        "whitespace-pre-wrap",
                        TEXT_SIZE[layer.size ?? "md"],
                        TEXT_STYLE[layer.style],
                      )}
                    >
                      {layer.text}
                    </span>
                  </div>
                ))}

              {timeline.assetLayers
                .filter(
                  (layer) =>
                    playhead >= layer.start - 0.02 &&
                    playhead <= layer.start + layer.duration + 0.02,
                )
                .map((layer) => {
                  const url = assetUrls[layer.assetId];
                  return (
                    <div
                      key={layer.id}
                      className={cn(
                        "pointer-events-none absolute flex max-w-[46%] flex-col",
                        TEXT_POSITION[layer.position],
                      )}
                      style={{ opacity: Math.max(0, Math.min(1, layer.opacity)) }}
                      data-testid={`asset-overlay-${layer.id}`}
                    >
                      {url ? (
                        // eslint-disable-next-line @next/next/no-img-element -- presigned S3 media, unknown dimensions
                        <img
                          src={url}
                          alt=""
                          className={cn(
                            "h-auto w-full object-contain drop-shadow-lg",
                            ASSET_SIZE[layer.size],
                          )}
                          draggable={false}
                        />
                      ) : (
                        <span className="rounded bg-black/60 px-2 py-1 text-[10px] text-white/80">
                          {assetLabels[layer.assetId] ?? "Overlay"} — media
                          unavailable in this preview
                        </span>
                      )}
                    </div>
                  );
                })}

              {safeAreas && (
                <div className="pointer-events-none absolute inset-[6%] rounded border border-dashed border-white/45">
                  <div className="absolute inset-[6%] rounded border border-dashed border-white/25" />
                  <span className="absolute -top-5 left-0 text-[10px] text-white/60">
                    Safe area
                  </span>
                </div>
              )}

              <div className="pointer-events-none absolute inset-x-0 bottom-0 flex items-center justify-between bg-gradient-to-t from-black/70 to-transparent px-3 pb-2 pt-6 text-[11px]">
                <span className="truncate">
                  {primaryWindow?.clip.title ?? "No clip"}
                  {primaryWindow ? ` · ${formatTimecode(playhead)}` : ""}
                </span>
                <span className="text-white/60">approximate preview</span>
              </div>
            </div>

            {visibleWindows.length > 1 && (
              <p className="text-muted-foreground text-[11px]">
                Crossfade in progress between{" "}
                {visibleWindows
                  .map((window) => `“${window.clip.title || "Clip"}”`)
                  .join(" and ")}
                .
              </p>
            )}

            <div className="flex items-center gap-2">
              <Button
                size="icon-sm"
                variant="outline"
                onClick={onTogglePlay}
                aria-label={playing ? "Pause preview" : "Play preview"}
              >
                {playing ? <Pause /> : <Play />}
              </Button>
              <input
                type="range"
                min={0}
                max={Math.max(0.01, duration)}
                step={0.01}
                value={Math.min(playhead, duration)}
                onChange={(event) => onScrub(Number(event.target.value))}
                className="accent-foreground min-w-0 flex-1"
                aria-label="Preview position"
              />
              <span className="text-muted-foreground w-24 shrink-0 text-right font-mono text-xs tabular-nums">
                {formatTimecode(playhead)} / {formatTimecode(duration)}
              </span>
              <Button
                size="icon-sm"
                variant={safeAreas ? "default" : "ghost"}
                onClick={() => setSafeAreas((value) => !value)}
                aria-pressed={safeAreas}
                aria-label="Toggle safe-area guides"
              >
                <Maximize2 />
              </Button>
            </div>
          </div>
        )}

        {mode === "approximate" && unlinkedAudio.length > 0 && (
          <p className="text-amber-600 dark:text-amber-400 mt-2 text-[11px]">
            {unlinkedAudio.length} audio track
            {unlinkedAudio.length === 1 ? "" : "s"} have no playable file in
            this browser preview. The render panel reports whether they are
            available to the renderer.
          </p>
        )}
        {timeline.assetLayers.some((layer) => !assetUrls[layer.assetId]) && (
          <p className="text-amber-600 dark:text-amber-400 mt-2 text-[11px]">
            {timeline.assetLayers.filter((layer) => !assetUrls[layer.assetId]).length}{" "}
            image overlay
            {timeline.assetLayers.filter((layer) => !assetUrls[layer.assetId]).length === 1
              ? " has"
              : "s have"}{" "}
            no playable media in this browser preview. The render will report
            the missing asset instead of silently dropping it.
          </p>
        )}

        {/* Hidden beds for uploaded project audio and catalog SFX; volume and
            fades follow the timeline. */}
        {timeline.audioLayers.map((layer) => {
          const src = audioSources[layer.id];
          if (!src) return null;
          return (
            <audio
              key={layer.id}
              ref={(element) => {
                audioRefs.current[layer.id] = element;
              }}
              src={src}
              preload="metadata"
              loop={layer.loop}
              muted={layer.muted}
              className="hidden"
            />
          );
        })}
      </div>
    </section>
  );
}
