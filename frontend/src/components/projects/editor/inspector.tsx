"use client";

import {
  Clapperboard,
  ImagePlus,
  Loader2,
  Trash2,
  Type as TypeIcon,
} from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { listShotVersions, selectShotVersion } from "~/actions/projects";
import type { EditorProject, EditorShotVersion } from "~/actions/projects";
import { ShotStatusBadge } from "~/components/projects/status-badges";
import { Button } from "~/components/ui/button";
import { Input } from "~/components/ui/input";
import { Label } from "~/components/ui/label";
import { Switch } from "~/components/ui/switch";
import { Textarea } from "~/components/ui/textarea";
import { cn } from "~/lib/utils";
import type {
  EditorAssetLayerV2,
  EditorClipV2,
  EditorTextLayerV2,
  EditorTimelineV2,
  OverlayPosition,
  SizePreset,
  TextPosition,
  TextStyle,
} from "./types";
import { MAX_FADE_SECONDS, clipOutputDuration } from "./timeline-model";

const OVERLAY_POSITIONS: Array<{ value: OverlayPosition; label: string }> = [
  { value: "top_left", label: "Top left" },
  { value: "top_right", label: "Top right" },
  { value: "bottom_left", label: "Bottom left" },
  { value: "bottom_right", label: "Bottom right" },
];

const TEXT_POSITIONS: Array<{ value: TextPosition; label: string }> = [
  { value: "top_left", label: "Top left" },
  { value: "top_center", label: "Top centre" },
  { value: "top_right", label: "Top right" },
  { value: "center", label: "Centre" },
  { value: "bottom_left", label: "Bottom left" },
  { value: "bottom_center", label: "Bottom centre" },
  { value: "bottom_right", label: "Bottom right" },
];

function seconds(value: string, fallback: number) {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : fallback;
}

function timecode(value: number) {
  return `${Math.max(0, value).toFixed(2)}s`;
}

export interface InspectorProps {
  projectId: string;
  project: EditorProject;
  timeline: EditorTimelineV2;
  selectedClip: EditorClipV2 | null;
  selectedText: EditorTextLayerV2 | null;
  selectedAsset: EditorAssetLayerV2 | null;
  assetLabels: Record<string, string>;
  assetPosition: number | null;
  assetCount: number;
  durationSeconds: number;
  captionsAvailable: boolean;
  lockedShotIds: ReadonlySet<string>;
  onSelect: (id: string | null) => void;
  onPatchClip: (id: string, patch: Partial<EditorClipV2>) => void;
  onPatchText: (id: string, patch: Partial<EditorTextLayerV2>) => void;
  onPatchAsset: (id: string, patch: Partial<EditorAssetLayerV2>) => void;
  onMoveAsset: (id: string, direction: -1 | 1) => void;
  onRemoveLayer: (id: string) => void;
  onAddText: () => void;
  onToggleCaptions: (enabled: boolean) => void;
  onProjectChanged: () => Promise<void> | void;
}

export function Inspector({
  projectId,
  project,
  timeline,
  selectedClip,
  selectedText,
  selectedAsset,
  assetLabels,
  assetPosition,
  assetCount,
  durationSeconds,
  captionsAvailable,
  lockedShotIds,
  onSelect,
  onPatchClip,
  onPatchText,
  onPatchAsset,
  onMoveAsset,
  onRemoveLayer,
  onAddText,
  onToggleCaptions,
  onProjectChanged,
}: InspectorProps) {
  const shot = selectedClip
    ? (project.shots.find((item) => item.id === selectedClip.shotId) ?? null)
    : null;

  const [versions, setVersions] = useState<EditorShotVersion[] | null>(null);
  const [versionsLoading, setVersionsLoading] = useState(false);
  const [switchingVersion, setSwitchingVersion] = useState<string | null>(null);

  const shotId = selectedClip?.shotId ?? null;
  useEffect(() => {
    setVersions(null);
  }, [shotId]);

  async function loadVersions() {
    if (!shotId) return;
    setVersionsLoading(true);
    try {
      const result = await listShotVersions(projectId, shotId);
      setVersions(result.versions);
    } catch (error) {
      toast.error(
        error instanceof Error ? error.message : "Couldn't load clip versions.",
      );
    } finally {
      setVersionsLoading(false);
    }
  }

  async function applyVersion(generationId: string) {
    if (!shotId) return;
    setSwitchingVersion(generationId);
    try {
      await selectShotVersion(projectId, shotId, generationId);
      toast.success("Switched this clip to that version.");
      await onProjectChanged();
      const result = await listShotVersions(projectId, shotId);
      setVersions(result.versions);
    } catch (error) {
      toast.error(
        error instanceof Error
          ? error.message
          : "Couldn't switch to that version.",
      );
    } finally {
      setSwitchingVersion(null);
    }
  }

  return (
    <div className="space-y-4">
      <section
        className="bg-card rounded-xl border"
        aria-label="Clip properties"
      >
        <div className="flex items-center justify-between gap-2 border-b px-3 py-2">
          <h2 className="text-sm font-medium">
            {selectedClip
              ? "Clip"
              : selectedText
                ? "Text overlay"
                : selectedAsset
                  ? "Image overlay"
                  : "Properties"}
          </h2>
          {Boolean(selectedClip ?? selectedText ?? selectedAsset) && (
            <Button
              size="xs"
              variant="ghost"
              onClick={() => onSelect(null)}
              aria-label="Clear selection"
            >
              Clear
            </Button>
          )}
        </div>

        <div className="space-y-4 p-3">
          {selectedClip && (
            <>
              <div className="flex items-center justify-between gap-2">
                <div className="flex min-w-0 items-center gap-2">
                  <Clapperboard
                    className="text-muted-foreground size-4 shrink-0"
                    aria-hidden
                  />
                  <span className="truncate text-sm font-medium">
                    {selectedClip.title || "Clip"}
                  </span>
                </div>
                {shot && <ShotStatusBadge status={shot.status} />}
              </div>

              {lockedShotIds.has(selectedClip.shotId) && (
                <p className="text-xs text-amber-600 dark:text-amber-400">
                  This clip&apos;s shot has no completed video yet. It stays on
                  the timeline as a locked placeholder and the video cannot
                  render until it is ready.
                </p>
              )}

              <div className="space-y-1">
                <Label htmlFor="clip-title" className="text-xs">
                  Label
                </Label>
                <Input
                  id="clip-title"
                  value={selectedClip.title}
                  maxLength={120}
                  onChange={(event) =>
                    onPatchClip(selectedClip.id, { title: event.target.value })
                  }
                />
              </div>

              <div className="bg-muted/40 rounded-lg p-2">
                <p className="text-muted-foreground text-[11px] tracking-wide uppercase">
                  Shot prompt
                </p>
                <p className="mt-1 text-xs leading-relaxed">
                  {shot?.prompt?.trim()
                    ? shot.prompt
                    : selectedClip.prompt?.trim()
                      ? selectedClip.prompt
                      : "No prompt recorded."}
                </p>
              </div>

              <div className="grid grid-cols-2 gap-2">
                <div className="space-y-1">
                  <Label htmlFor="trim-start" className="text-xs">
                    Trim start (s)
                  </Label>
                  <Input
                    id="trim-start"
                    type="number"
                    min={0}
                    max={Math.max(
                      0,
                      selectedClip.duration - selectedClip.trimEnd - 0.2,
                    )}
                    step={0.1}
                    value={selectedClip.trimStart}
                    onChange={(event) =>
                      onPatchClip(selectedClip.id, {
                        trimStart: seconds(
                          event.target.value,
                          selectedClip.trimStart,
                        ),
                      })
                    }
                  />
                </div>
                <div className="space-y-1">
                  <Label htmlFor="trim-end" className="text-xs">
                    Trim end (s)
                  </Label>
                  <Input
                    id="trim-end"
                    type="number"
                    min={0}
                    max={Math.max(
                      0,
                      selectedClip.duration - selectedClip.trimStart - 0.2,
                    )}
                    step={0.1}
                    value={selectedClip.trimEnd}
                    onChange={(event) =>
                      onPatchClip(selectedClip.id, {
                        trimEnd: seconds(
                          event.target.value,
                          selectedClip.trimEnd,
                        ),
                      })
                    }
                  />
                </div>
              </div>
              <p className="text-muted-foreground text-[11px]">
                Source {timecode(selectedClip.duration)} · on timeline{" "}
                {timecode(clipOutputDuration(selectedClip))}
              </p>

              <div className="space-y-2">
                <div className="grid grid-cols-2 gap-2">
                  <div className="space-y-1">
                    <Label htmlFor="clip-transition" className="text-xs">
                      Incoming transition
                    </Label>
                    <select
                      id="clip-transition"
                      className="border-input bg-background h-9 w-full rounded-md border px-2 text-sm"
                      value={selectedClip.transition}
                      onChange={(event) =>
                        onPatchClip(selectedClip.id, {
                          transition: event.target.value as "none" | "fade",
                        })
                      }
                    >
                      <option value="none">Hard cut</option>
                      <option value="fade">Crossfade</option>
                    </select>
                  </div>
                  <div className="space-y-1">
                    <Label htmlFor="clip-fade" className="text-xs">
                      Fade {selectedClip.transition === "fade" ? "(s)" : "off"}
                    </Label>
                    <Input
                      id="clip-fade"
                      type="number"
                      min={0.05}
                      max={MAX_FADE_SECONDS}
                      step={0.05}
                      disabled={selectedClip.transition !== "fade"}
                      value={
                        selectedClip.transition === "fade"
                          ? (selectedClip.transitionDuration ?? 0.3)
                          : ""
                      }
                      onChange={(event) =>
                        onPatchClip(selectedClip.id, {
                          transitionDuration: seconds(
                            event.target.value,
                            selectedClip.transitionDuration ?? 0.3,
                          ),
                        })
                      }
                    />
                  </div>
                </div>
                <p className="text-muted-foreground text-[11px]">
                  A fade overlaps the previous clip, so the timeline gets
                  shorter. Maximum {MAX_FADE_SECONDS}s.
                </p>
              </div>

              <div className="space-y-2 border-t pt-3">
                <div className="flex items-center justify-between">
                  <Label htmlFor="clip-volume" className="text-xs">
                    Clip volume · {selectedClip.volume}%
                  </Label>
                  <div className="flex items-center gap-2">
                    <span className="text-muted-foreground text-[11px]">
                      Mute
                    </span>
                    <Switch
                      size="sm"
                      checked={selectedClip.muted}
                      onCheckedChange={(checked) =>
                        onPatchClip(selectedClip.id, { muted: checked })
                      }
                      aria-label="Mute this clip"
                    />
                  </div>
                </div>
                <input
                  id="clip-volume"
                  type="range"
                  min={0}
                  max={100}
                  step={1}
                  value={selectedClip.volume}
                  onChange={(event) =>
                    onPatchClip(selectedClip.id, {
                      volume: Number(event.target.value),
                    })
                  }
                  className="accent-foreground w-full"
                />
              </div>

              <div className="space-y-2 border-t pt-3">
                <p className="text-xs font-medium">This clip&apos;s shot</p>
                <p className="text-muted-foreground text-xs">
                  New clip attempts are paused until Vivid can issue and lock a
                  confirmed credit quote. Your saved version remains available.
                </p>
                <div className="flex flex-wrap gap-2">
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() => void loadVersions()}
                    disabled={versionsLoading}
                  >
                    {versionsLoading ? (
                      <Loader2 className="animate-spin" />
                    ) : null}
                    {versionsLoading ? "Loading…" : "Versions"}
                  </Button>
                </div>

                {versions && (
                  <div className="space-y-2 rounded-lg border p-2">
                    {versions.length === 0 ? (
                      <p className="text-muted-foreground text-xs">
                        No completed versions yet.
                      </p>
                    ) : (
                      versions.map((version, index) => (
                        <div
                          key={version.id}
                          className="flex items-center justify-between gap-2 rounded-md border p-1.5"
                        >
                          <div className="min-w-0">
                            <p className="truncate text-xs font-medium">
                              v{versions.length - index}
                              {version.selected ? " · current" : ""}
                            </p>
                            <p className="text-muted-foreground text-[11px]">
                              {version.status}
                              {version.duration_seconds
                                ? ` · ${version.duration_seconds.toFixed(1)}s`
                                : ""}
                            </p>
                          </div>
                          <Button
                            size="xs"
                            variant={version.selected ? "secondary" : "outline"}
                            disabled={
                              version.selected ||
                              version.status !== "completed" ||
                              switchingVersion !== null
                            }
                            onClick={() => void applyVersion(version.id)}
                          >
                            {switchingVersion === version.id
                              ? "Switching…"
                              : "Use"}
                          </Button>
                        </div>
                      ))
                    )}
                  </div>
                )}
              </div>
            </>
          )}

          {selectedText && (
            <>
              <div className="flex items-center gap-2">
                <TypeIcon
                  className="text-muted-foreground size-4"
                  aria-hidden
                />
                <span className="text-sm font-medium">Text overlay</span>
              </div>
              <div className="space-y-1">
                <Label htmlFor="text-content" className="text-xs">
                  Text
                </Label>
                <Textarea
                  id="text-content"
                  value={selectedText.text}
                  rows={3}
                  maxLength={500}
                  onChange={(event) =>
                    onPatchText(selectedText.id, { text: event.target.value })
                  }
                />
              </div>
              <div className="grid grid-cols-2 gap-2">
                <div className="space-y-1">
                  <Label htmlFor="text-start" className="text-xs">
                    Starts at (s)
                  </Label>
                  <Input
                    id="text-start"
                    type="number"
                    min={0}
                    max={Math.max(0, durationSeconds)}
                    step={0.1}
                    value={selectedText.start}
                    onChange={(event) =>
                      onPatchText(selectedText.id, {
                        start: seconds(event.target.value, selectedText.start),
                      })
                    }
                  />
                </div>
                <div className="space-y-1">
                  <Label htmlFor="text-duration" className="text-xs">
                    Shows for (s)
                  </Label>
                  <Input
                    id="text-duration"
                    type="number"
                    min={0.5}
                    max={600}
                    step={0.1}
                    value={selectedText.duration}
                    onChange={(event) =>
                      onPatchText(selectedText.id, {
                        duration: seconds(
                          event.target.value,
                          selectedText.duration,
                        ),
                      })
                    }
                  />
                </div>
              </div>
              <div className="grid grid-cols-2 gap-2">
                <div className="space-y-1">
                  <Label htmlFor="text-style" className="text-xs">
                    Style
                  </Label>
                  <select
                    id="text-style"
                    className="border-input bg-background h-9 w-full rounded-md border px-2 text-sm"
                    value={selectedText.style}
                    onChange={(event) =>
                      onPatchText(selectedText.id, {
                        style: event.target.value as TextStyle,
                      })
                    }
                  >
                    <option value="title">Title</option>
                    <option value="caption">Caption</option>
                    <option value="label">Label</option>
                  </select>
                </div>
                <div className="space-y-1">
                  <Label htmlFor="text-size" className="text-xs">
                    Size
                  </Label>
                  <select
                    id="text-size"
                    className="border-input bg-background h-9 w-full rounded-md border px-2 text-sm"
                    value={selectedText.size ?? "md"}
                    onChange={(event) =>
                      onPatchText(selectedText.id, {
                        size: event.target.value as SizePreset,
                      })
                    }
                  >
                    <option value="sm">Small</option>
                    <option value="md">Medium</option>
                    <option value="lg">Large</option>
                  </select>
                </div>
              </div>
              <div className="space-y-1">
                <Label htmlFor="text-position" className="text-xs">
                  Position
                </Label>
                <select
                  id="text-position"
                  className="border-input bg-background h-9 w-full rounded-md border px-2 text-sm"
                  value={selectedText.position ?? "center"}
                  onChange={(event) =>
                    onPatchText(selectedText.id, {
                      position: event.target.value as TextPosition,
                    })
                  }
                >
                  {TEXT_POSITIONS.map((position) => (
                    <option key={position.value} value={position.value}>
                      {position.label}
                    </option>
                  ))}
                </select>
              </div>
              <Button
                size="sm"
                variant="outline"
                onClick={() => onRemoveLayer(selectedText.id)}
              >
                <Trash2 />
                Remove text overlay
              </Button>
            </>
          )}

          {selectedAsset && (
            <>
              <div className="flex items-center gap-2">
                <ImagePlus
                  className="text-muted-foreground size-4"
                  aria-hidden
                />
                <span className="text-sm font-medium">
                  {assetLabels[selectedAsset.assetId] ?? selectedAsset.assetId}
                </span>
              </div>
              <div className="grid grid-cols-2 gap-2">
                <div className="space-y-1">
                  <Label htmlFor="asset-start" className="text-xs">
                    Starts at (s)
                  </Label>
                  <Input
                    id="asset-start"
                    type="number"
                    min={0}
                    max={Math.max(0, durationSeconds)}
                    step={0.1}
                    value={selectedAsset.start}
                    onChange={(event) =>
                      onPatchAsset(selectedAsset.id, {
                        start: seconds(event.target.value, selectedAsset.start),
                      })
                    }
                  />
                </div>
                <div className="space-y-1">
                  <Label htmlFor="asset-duration" className="text-xs">
                    Shows for (s)
                  </Label>
                  <Input
                    id="asset-duration"
                    type="number"
                    min={0.5}
                    max={Math.max(0.5, durationSeconds)}
                    step={0.1}
                    value={selectedAsset.duration}
                    onChange={(event) =>
                      onPatchAsset(selectedAsset.id, {
                        duration: seconds(
                          event.target.value,
                          selectedAsset.duration,
                        ),
                      })
                    }
                  />
                </div>
              </div>
              <div className="grid grid-cols-2 gap-2">
                <div className="space-y-1">
                  <Label htmlFor="asset-position" className="text-xs">
                    Position
                  </Label>
                  <select
                    id="asset-position"
                    className="border-input bg-background h-9 w-full rounded-md border px-2 text-sm"
                    value={selectedAsset.position}
                    onChange={(event) =>
                      onPatchAsset(selectedAsset.id, {
                        position: event.target.value as OverlayPosition,
                      })
                    }
                  >
                    {OVERLAY_POSITIONS.map((position) => (
                      <option key={position.value} value={position.value}>
                        {position.label}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="space-y-1">
                  <Label htmlFor="asset-size" className="text-xs">
                    Size
                  </Label>
                  <select
                    id="asset-size"
                    className="border-input bg-background h-9 w-full rounded-md border px-2 text-sm"
                    value={selectedAsset.size}
                    onChange={(event) =>
                      onPatchAsset(selectedAsset.id, {
                        size: event.target.value as SizePreset,
                      })
                    }
                  >
                    <option value="sm">Small</option>
                    <option value="md">Medium</option>
                    <option value="lg">Large</option>
                  </select>
                </div>
              </div>
              <div className="space-y-1">
                <Label htmlFor="asset-opacity" className="text-xs">
                  Opacity — {Math.round(selectedAsset.opacity * 100)}%
                </Label>
                <input
                  id="asset-opacity"
                  type="range"
                  min={0}
                  max={1}
                  step={0.05}
                  value={selectedAsset.opacity}
                  onChange={(event) =>
                    onPatchAsset(selectedAsset.id, {
                      opacity: Number(event.target.value),
                    })
                  }
                  className="accent-foreground w-full"
                />
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <Button
                  size="sm"
                  variant="outline"
                  disabled={assetPosition === null || assetPosition <= 0}
                  onClick={() => onMoveAsset(selectedAsset.id, -1)}
                  aria-label="Send overlay backward"
                >
                  Send backward
                </Button>
                <Button
                  size="sm"
                  variant="outline"
                  disabled={
                    assetPosition === null ||
                    assetCount === 0 ||
                    assetPosition >= assetCount - 1
                  }
                  onClick={() => onMoveAsset(selectedAsset.id, 1)}
                  aria-label="Bring overlay forward"
                >
                  Bring forward
                </Button>
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => onRemoveLayer(selectedAsset.id)}
                >
                  <Trash2 />
                  Remove overlay
                </Button>
              </div>
              <p className="text-muted-foreground text-[11px]">
                Overlays later in the stack draw on top. The export renders the
                same order, position, size, and opacity.
              </p>
            </>
          )}

          {!selectedClip && !selectedText && !selectedAsset && (
            <div className="space-y-3">
              <p className="text-muted-foreground text-xs leading-relaxed">
                Select a clip on the timeline to trim it, add a transition,
                change its volume, regenerate the shot, or switch versions.
                Select a text overlay to edit its wording and placement, or an
                image overlay to move, resize, and fade it.
              </p>
              <Button size="sm" variant="outline" onClick={onAddText}>
                <TypeIcon />
                Add text overlay at the playhead
              </Button>
            </div>
          )}
        </div>
      </section>

      <section
        className="bg-card rounded-xl border"
        aria-label="Image overlays"
      >
        <div className="flex items-center justify-between gap-2 border-b px-3 py-2">
          <h2 className="text-sm font-medium">Image overlays</h2>
          <span className="text-muted-foreground text-[11px]">
            {timeline.assetLayers.length} layer
            {timeline.assetLayers.length === 1 ? "" : "s"}
          </span>
        </div>
        <div className="space-y-2 p-3">
          {timeline.assetLayers.length === 0 ? (
            <p className="text-muted-foreground text-xs">
              Insert a built-in asset or one of your uploaded images from the
              Assets panel. Overlays appear above the video and are rendered
              into preview and export.
            </p>
          ) : (
            <div className="space-y-1">
              {timeline.assetLayers
                .map((layer, index) => ({ layer, index }))
                .reverse()
                .map(({ layer, index }) => (
                  <div
                    key={layer.id}
                    className={cn(
                      "flex items-center justify-between gap-2 rounded-md border px-2 py-1.5",
                      timeline.selectedId === layer.id &&
                        "border-foreground/40",
                    )}
                  >
                    <button
                      type="button"
                      className="min-w-0 flex-1 text-left text-xs hover:underline"
                      onClick={() => onSelect(layer.id)}
                      aria-pressed={timeline.selectedId === layer.id}
                    >
                      <span className="block truncate">
                        {index + 1}.{" "}
                        {assetLabels[layer.assetId] ?? layer.assetId}
                      </span>
                      <span className="text-muted-foreground text-[11px]">
                        {timecode(layer.start)} →{" "}
                        {timecode(layer.start + layer.duration)} ·{" "}
                        {layer.position.replace("_", " ")} · {layer.size} ·{" "}
                        {Math.round(layer.opacity * 100)}%
                      </span>
                    </button>
                    <Button
                      size="icon-xs"
                      variant="ghost"
                      aria-label={`Remove overlay ${index + 1}`}
                      onClick={() => onRemoveLayer(layer.id)}
                    >
                      <Trash2 />
                    </Button>
                  </div>
                ))}
            </div>
          )}
        </div>
      </section>

      <section
        className="bg-card rounded-xl border"
        aria-label="Text and captions"
      >
        <div className="border-b px-3 py-2">
          <h2 className="text-sm font-medium">Text &amp; captions</h2>
        </div>
        <div className="space-y-3 p-3">
          <div className="flex items-center justify-between gap-2">
            <div>
              <p className="text-sm">Add a text overlay</p>
              <p className="text-muted-foreground text-[11px]">
                {timeline.textLayers.length} overlay
                {timeline.textLayers.length === 1 ? "" : "s"} on the timeline
              </p>
            </div>
            <Button size="sm" variant="outline" onClick={onAddText}>
              <TypeIcon />
              Add
            </Button>
          </div>
          {timeline.textLayers.length > 0 && (
            <div className="space-y-1">
              {timeline.textLayers.map((layer) => (
                <div
                  key={layer.id}
                  className="flex items-center justify-between gap-2 rounded-md border px-2 py-1.5"
                >
                  <button
                    type="button"
                    className="min-w-0 flex-1 text-left text-xs hover:underline"
                    onClick={() => onSelect(layer.id)}
                  >
                    <span className="block truncate">
                      {layer.text || "(empty text)"}
                    </span>
                    <span className="text-muted-foreground text-[11px]">
                      {timecode(layer.start)} →{" "}
                      {timecode(layer.start + layer.duration)}
                    </span>
                  </button>
                  <Button
                    size="icon-xs"
                    variant="ghost"
                    aria-label="Remove text overlay"
                    onClick={() => onRemoveLayer(layer.id)}
                  >
                    <Trash2 />
                  </Button>
                </div>
              ))}
            </div>
          )}

          <div className="flex items-center justify-between gap-2 border-t pt-3">
            <div>
              <p className="text-sm">Captions</p>
              <p className="text-muted-foreground text-[11px]">
                {captionsAvailable
                  ? "Burn the generated caption track into the video."
                  : "No caption track has been produced for this project yet."}
              </p>
            </div>
            <Switch
              checked={timeline.captions.enabled && captionsAvailable}
              disabled={!captionsAvailable}
              onCheckedChange={onToggleCaptions}
              aria-label="Include captions"
            />
          </div>
        </div>
      </section>
    </div>
  );
}
