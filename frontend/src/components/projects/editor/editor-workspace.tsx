"use client";

import {
  ArrowLeft,
  Clapperboard,
  Loader2,
  Pause,
  Play,
  SkipBack,
  SkipForward,
  StepBack,
  StepForward,
  TriangleAlert,
} from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { toast } from "sonner";
import {
  getAssetLibrary,
  getProject,
  getRenderJob,
  listProjectAssets,
  queuePreviewRender,
  requestEditorRender,
  saveEditorTimelineV2,
} from "~/actions/projects";
import type {
  AssetLibraryResponse,
  EditorAsset,
  EditorProject,
  EditorRenderJob,
  LibraryAsset,
} from "~/actions/projects";
import { Button } from "~/components/ui/button";
import { cn } from "~/lib/utils";
import { AudioPanel } from "./audio-panel";
import { AssetLibrary } from "./asset-library";
import type { AssetInsert } from "./asset-library";
import { Inspector } from "./inspector";
import { PreviewCanvas } from "./preview-canvas";
import type { PreviewMode } from "./preview-canvas";
import { RenderPanel } from "./render-panel";
import { TimelinePanel } from "./timeline-panel";
import type { ClipTrimPatch } from "./timeline-panel";
import { ProductionBudgetPanel } from "~/components/projects/production-budget-panel";
import { ProductionDagPanel } from "~/components/projects/production-dag-panel";
import type {
  EditorAssetLayerV2,
  EditorClipV2,
  EditorTimelineDocument,
  EditorTimelineV2,
  EditorTextLayerV2,
  RenderSummary,
} from "./types";
import {
  DEFAULT_ASSET_LAYER_SECONDS,
  MAX_FADE_SECONDS,
  brandKitMusicLayer,
  catalogSfxLayer,
  clampAudioLayerTiming,
  clipWindows,
  formatTimecode,
  insertAssetLayer,
  isRenderJobActive,
  latestLayerEnd,
  moveAssetLayer,
  normalizeTimeline,
  patchAssetLayer,
  renderStaleReasons,
  serializeTimeline,
  timelineDuration,
  timelineFromShots,
} from "./timeline-model";

const AUTOSAVE_DELAY_MS = 900;
const PROJECT_POLL_MS = 4000;
const PREVIEW_POLL_MS = 2500;
const PREVIEW_MAX_SECONDS_FALLBACK = 120;

function clamp(value: number, min: number, max: number) {
  return Math.max(min, Math.min(max, value));
}

function round(value: number) {
  return Math.round(value * 100) / 100;
}

let idCounter = 0;
function newId(prefix: string) {
  idCounter += 1;
  return `${prefix}_${Date.now().toString(36)}_${idCounter}`;
}

type SaveState = "saved" | "dirty" | "saving" | "error";

type ConflictState = {
  message: string;
  revision: number;
  timeline: EditorTimelineDocument | null;
};

function initialTimeline(project: EditorProject): EditorTimelineV2 {
  let base: EditorTimelineV2 | null = null;
  if (project.editor_timeline) {
    try {
      base = normalizeTimeline(project.editor_timeline);
    } catch {
      // A malformed stored document should never block editing generated
      // media. Fall through and rebuild the timeline from the project's shots.
      base = null;
    }
  }
  return timelineFromShots(project.shots, {
    existing: base,
    aspectRatio: project.aspect_ratio,
  });
}

export function EditorWorkspace({ project: initialProject }: { project: EditorProject }) {
  const projectId = initialProject.id;
  const [timeline, setTimeline] = useState<EditorTimelineV2>(() =>
    initialTimeline(initialProject),
  );
  const timelineRef = useRef(timeline);
  const [revision, setRevision] = useState(
    initialProject.timeline_revision ?? timeline.revision,
  );
  const revisionRef = useRef(revision);
  const [renderedRevision, setRenderedRevision] = useState<number | null>(
    initialProject.rendered_revision ?? null,
  );
  const [saveState, setSaveState] = useState<SaveState>("saved");
  const [saveError, setSaveError] = useState<string | null>(null);
  const [saveReasons, setSaveReasons] = useState<string[]>([]);
  const [conflict, setConflict] = useState<ConflictState | null>(null);
  const conflictRef = useRef<ConflictState | null>(null);

  const [project, setProject] = useState<EditorProject>(initialProject);
  const [projectError, setProjectError] = useState<string | null>(null);

  const [playhead, setPlayhead] = useState(0);
  const playheadRef = useRef(0);
  playheadRef.current = playhead;
  const [playing, setPlaying] = useState(false);
  const [previewMode, setPreviewMode] = useState<PreviewMode>("approximate");

  const [assets, setAssets] = useState<EditorAsset[]>([]);
  const [assetsLoading, setAssetsLoading] = useState(true);
  const [assetsError, setAssetsError] = useState<string | null>(null);

  const [library, setLibrary] = useState<AssetLibraryResponse | null>(null);
  const [libraryLoading, setLibraryLoading] = useState(true);
  const [libraryError, setLibraryError] = useState<string | null>(null);
  const [imageAssets, setImageAssets] = useState<EditorAsset[]>([]);
  const [imageAssetsLoading, setImageAssetsLoading] = useState(true);
  const [imageAssetsError, setImageAssetsError] = useState<string | null>(null);

  const [previewJob, setPreviewJob] = useState<EditorRenderJob | null>(null);
  const [previewBusy, setPreviewBusy] = useState(false);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [previewNotice, setPreviewNotice] = useState<string | null>(null);
  const [previewMaxSeconds, setPreviewMaxSeconds] = useState(
    PREVIEW_MAX_SECONDS_FALLBACK,
  );

  const [masterBusy, setMasterBusy] = useState(false);
  const [masterError, setMasterError] = useState<string | null>(null);
  const [masterRequest, setMasterRequest] = useState<{
    previousId: string | null;
    at: number;
  } | null>(null);

  const dirtyRef = useRef(false);
  const savingRef = useRef(false);
  const pendingRef = useRef(false);
  const mountedRef = useRef(true);
  const saveTimerRef = useRef<number | null>(null);
  const removedShotIdsRef = useRef<Set<string>>(new Set());
  const flushRef = useRef<() => Promise<boolean>>(async () => true);

  const duration = useMemo(() => timelineDuration(timeline), [timeline]);
  const layerEnd = useMemo(() => latestLayerEnd(timeline), [timeline]);

  const shotsById = useMemo(
    () => new Map(project.shots.map((shot) => [shot.id, shot])),
    [project.shots],
  );
  const shotVersions = useMemo(
    () =>
      Object.fromEntries(
        project.shots.map((shot) => [shot.id, shot.generation_id ?? null]),
      ) as Record<string, string | null>,
    [project.shots],
  );
  const shotThumbnails = useMemo(
    () =>
      Object.fromEntries(
        project.shots.map((shot) => [shot.id, shot.thumbnail_url ?? null]),
      ) as Record<string, string | null>,
    [project.shots],
  );

  const lockedShotIds = useMemo(() => {
    const locked = new Set<string>();
    for (const clip of timeline.clips) {
      const shot = shotsById.get(clip.shotId);
      if (shot?.status !== "completed") locked.add(clip.shotId);
    }
    return locked;
  }, [timeline.clips, shotsById]);

  const selectedClip =
    timeline.clips.find((clip) => clip.id === timeline.selectedId) ?? null;
  const selectedText =
    timeline.textLayers.find((layer) => layer.id === timeline.selectedId) ??
    null;
  const selectedAudio =
    timeline.audioLayers.find((layer) => layer.id === timeline.selectedId) ??
    null;
  const selectedAsset =
    timeline.assetLayers.find((layer) => layer.id === timeline.selectedId) ??
    null;
  const selectedAssetIndex = selectedAsset
    ? timeline.assetLayers.findIndex((layer) => layer.id === selectedAsset.id)
    : null;

  // A timeline assetId is either a catalog id (`lib_*` / `library:*`) or a
  // project asset id. Both resolve to a URL here; anything unresolved renders
  // as an explicit "media unavailable" notice instead of a silent gap.
  const assetUrls = useMemo(() => {
    const urls: Record<string, string> = {};
    for (const image of imageAssets) {
      urls[image.id] = image.preview_url;
    }
    for (const entry of library?.assets ?? []) {
      if (!entry.media_url) continue;
      urls[entry.id] = entry.media_url;
      urls[`library:${entry.id}`] = entry.media_url;
    }
    return urls;
  }, [imageAssets, library]);

  const assetLabels = useMemo(() => {
    const labels: Record<string, string> = {};
    for (const image of imageAssets) {
      labels[image.id] = image.file_name;
    }
    for (const entry of library?.assets ?? []) {
      labels[entry.id] = entry.title;
      labels[`library:${entry.id}`] = entry.title;
    }
    return labels;
  }, [imageAssets, library]);

  const masterRender = project.latest_render ?? null;
  const masterSummary: RenderSummary | null = masterRender
    ? {
        id: masterRender.id,
        purpose: masterRender.purpose,
        status: masterRender.status,
        timeline_revision: masterRender.timeline_revision,
        shot_versions: masterRender.shot_versions,
        output_url: masterRender.output_url,
        duration_seconds: masterRender.duration_seconds,
        completed_at: masterRender.completed_at,
      }
    : null;
  const staleReasons = useMemo(
    () => renderStaleReasons(masterSummary, revision, shotVersions),
    // `masterSummary` is rebuilt per render; its primitive fields are what matter.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [
      masterRender?.id,
      masterRender?.status,
      masterRender?.timeline_revision,
      masterRender?.shot_versions,
      revision,
      shotVersions,
    ],
  );

  const previewSummary: RenderSummary | null = previewJob
    ? {
        id: previewJob.id,
        purpose: previewJob.purpose,
        status: previewJob.status,
        timeline_revision: previewJob.timeline_revision,
        shot_versions: previewJob.shot_versions,
        output_url: previewJob.output_url,
        duration_seconds: previewJob.duration_seconds,
        completed_at: previewJob.completed_at,
      }
    : null;
  const previewStale = useMemo(
    () => renderStaleReasons(previewSummary, revision, shotVersions).length > 0,
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [
      previewJob?.id,
      previewJob?.status,
      previewJob?.timeline_revision,
      previewJob?.shot_versions,
      revision,
      shotVersions,
    ],
  );

  const pollNeeded = Boolean(
    isRenderJobActive(masterRender?.status) ||
      isRenderJobActive(previewJob?.status) ||
      ["planning", "generating", "assembling"].includes(project.status) ||
      project.shots.some((shot) =>
        ["pending", "queued", "processing"].includes(shot.status),
      ) ||
      masterRequest,
  );

  const scheduleSave = useCallback(() => {
    if (saveTimerRef.current) window.clearTimeout(saveTimerRef.current);
    saveTimerRef.current = window.setTimeout(() => {
      saveTimerRef.current = null;
      void flushRef.current();
    }, AUTOSAVE_DELAY_MS);
  }, []);

  const flushSave = useCallback(async (): Promise<boolean> => {
    if (conflictRef.current) return false;
    if (savingRef.current) {
      pendingRef.current = true;
      return false;
    }
    if (!dirtyRef.current) return true;
    const snapshot = timelineRef.current;
    try {
      serializeTimeline(snapshot);
    } catch (error) {
      dirtyRef.current = true;
      setSaveState("error");
      setSaveError(
        error instanceof Error
          ? error.message
          : "The timeline is too large to save.",
      );
      return false;
    }

    savingRef.current = true;
    dirtyRef.current = false;
    pendingRef.current = false;
    setSaveState("saving");
    setSaveError(null);
    setSaveReasons([]);

    const result = await saveEditorTimelineV2(
      projectId,
      snapshot,
      revisionRef.current,
    );

    savingRef.current = false;
    if (!mountedRef.current) return result.ok;

    if (result.ok) {
      revisionRef.current = result.revision;
      setRevision(result.revision);
      setRenderedRevision(result.renderedRevision);
      if (!dirtyRef.current) {
        timelineRef.current = result.timeline;
        setTimeline(result.timeline);
        setSaveState("saved");
      } else {
        setSaveState("dirty");
      }
      if (dirtyRef.current || pendingRef.current) scheduleSave();
      return true;
    }

    if (result.kind === "conflict") {
      dirtyRef.current = true;
      const next: ConflictState = {
        message: result.message,
        revision: result.currentRevision,
        timeline: result.currentTimeline,
      };
      conflictRef.current = next;
      setConflict(next);
      setSaveState("error");
      return false;
    }

    dirtyRef.current = true;
    setSaveState("error");
    setSaveError(result.message);
    setSaveReasons(result.reasons);
    return false;
  }, [projectId, scheduleSave]);

  flushRef.current = flushSave;

  const update = useCallback(
    (updater: (draft: EditorTimelineV2) => EditorTimelineV2) => {
      const next = updater(timelineRef.current);
      if (next === timelineRef.current) return;
      timelineRef.current = next;
      setTimeline(next);
      dirtyRef.current = true;
      setSaveState("dirty");
      scheduleSave();
    },
    [scheduleSave],
  );

  const selectLayer = useCallback((id: string | null) => {
    const next = { ...timelineRef.current, selectedId: id };
    timelineRef.current = next;
    setTimeline(next);
  }, []);

  const setZoom = useCallback((zoom: number) => {
    const next = { ...timelineRef.current, zoom };
    timelineRef.current = next;
    setTimeline(next);
  }, []);

  const patchClip = useCallback(
    (id: string, patch: Partial<EditorClipV2>) => {
      update((draft) => ({
        ...draft,
        clips: draft.clips.map((clip) => {
          if (clip.id !== id) return clip;
          const next: EditorClipV2 = { ...clip, ...patch };
          next.duration = Math.max(0.2, next.duration);
          next.trimStart = clamp(next.trimStart, 0, next.duration - 0.2);
          next.trimEnd = clamp(
            next.trimEnd,
            0,
            next.duration - next.trimStart - 0.2,
          );
          next.volume = clamp(next.volume, 0, 100);
          if (next.transition === "fade") {
            next.transitionDuration = clamp(
              next.transitionDuration ?? 0.3,
              0.05,
              MAX_FADE_SECONDS,
            );
          } else {
            delete next.transitionDuration;
          }
          return next;
        }),
      }));
    },
    [update],
  );

  const patchTextLayer = useCallback(
    (id: string, patch: Partial<EditorTextLayerV2>) => {
      update((draft) => ({
        ...draft,
        textLayers: draft.textLayers.map((layer) => {
          if (layer.id !== id) return layer;
          const next: EditorTextLayerV2 = { ...layer, ...patch };
          next.text = next.text.slice(0, 500);
          next.start = Math.max(0, round(next.start));
          next.duration = clamp(round(next.duration), 0.5, 600);
          return next;
        }),
      }));
    },
    [update],
  );

  const removeLayer = useCallback(
    (id: string) => {
      const clip = timelineRef.current.clips.find((item) => item.id === id);
      if (clip) removedShotIdsRef.current.add(clip.shotId);
      update((draft) => ({
        ...draft,
        clips: draft.clips.filter((item) => item.id !== id),
        textLayers: draft.textLayers.filter((item) => item.id !== id),
        audioLayers: draft.audioLayers.filter((item) => item.id !== id),
        assetLayers: draft.assetLayers.filter((item) => item.id !== id),
        selectedId: draft.selectedId === id ? null : draft.selectedId,
      }));
    },
    [update],
  );

  const addAssetLayer = useCallback(
    (insert: AssetInsert) => {
      const videoDuration = Math.max(0.5, timelineDuration(timelineRef.current));
      const layer: EditorAssetLayerV2 = {
        id: newId("asset"),
        assetId: insert.assetId,
        start: clamp(playhead, 0, Math.max(0, videoDuration - 0.5)),
        duration: Math.min(DEFAULT_ASSET_LAYER_SECONDS, videoDuration),
        position: insert.position,
        size: insert.size,
        opacity: clamp(insert.opacity, 0, 1),
      };
      // A `text_plate` is a blank title band with no baked-in copy, so the
      // plate alone would render as an empty box. Pairing it with a text layer
      // at the declared slot is the documented contract, and both layers share
      // the plate's timing so they cannot drift apart.
      const plate = insert.textSlot ?? null;
      const paired: EditorTextLayerV2 | null = plate
        ? {
            id: newId("text"),
            text: "Your title here".slice(0, plate.maxChars),
            start: layer.start,
            duration: layer.duration,
            style: "title",
            position: plate.position,
            size: plate.size,
          }
        : null;
      update((draft) => ({
        ...draft,
        assetLayers: insertAssetLayer(draft.assetLayers, layer, videoDuration),
        textLayers: paired ? [...draft.textLayers, paired] : draft.textLayers,
        selectedId: paired ? paired.id : layer.id,
      }));
      toast.success(
        paired
          ? `${insert.title} added with an editable text layer.`
          : `${insert.title} added at the playhead.`,
      );
    },
    [playhead, update],
  );

  const patchAsset = useCallback(
    (id: string, patch: Partial<EditorAssetLayerV2>) => {
      update((draft) => ({
        ...draft,
        assetLayers: patchAssetLayer(
          draft.assetLayers,
          id,
          patch,
          Math.max(0.5, timelineDuration(draft)),
        ),
      }));
    },
    [update],
  );

  const moveAsset = useCallback(
    (id: string, direction: -1 | 1) => {
      update((draft) => ({
        ...draft,
        assetLayers: moveAssetLayer(draft.assetLayers, id, direction),
      }));
    },
    [update],
  );

  const moveClip = useCallback(
    (id: string, direction: -1 | 1) => {
      update((draft) => {
        const index = draft.clips.findIndex((clip) => clip.id === id);
        const target = index + direction;
        if (index < 0 || target < 0 || target >= draft.clips.length) {
          return draft;
        }
        const clips = [...draft.clips];
        const [moved] = clips.splice(index, 1);
        if (!moved) return draft;
        clips.splice(target, 0, moved);
        return { ...draft, clips };
      });
    },
    [update],
  );

  const reorderClip = useCallback(
    (id: string, targetIndex: number) => {
      update((draft) => {
        const index = draft.clips.findIndex((clip) => clip.id === id);
        if (index < 0 || index === targetIndex) return draft;
        const clips = [...draft.clips];
        const [moved] = clips.splice(index, 1);
        if (!moved) return draft;
        clips.splice(clamp(targetIndex, 0, clips.length), 0, moved);
        return { ...draft, clips };
      });
    },
    [update],
  );

  const splitClip = useCallback(
    (id: string) => {
      const current = timelineRef.current;
      const clip = current.clips.find((item) => item.id === id);
      const window = clipWindows(current.clips).find(
        (entry) => entry.clip.id === id,
      );
      if (!clip || !window) return;
      const offset = playheadRef.current - window.start;
      const visible = clip.duration - clip.trimStart - clip.trimEnd;
      if (offset < 0.25 || offset > visible - 0.25) {
        toast.error("Move the playhead inside the clip to split it.");
        return;
      }
      const splitSource = clip.trimStart + offset;
      const left: EditorClipV2 = {
        ...clip,
        trimEnd: Math.max(0, clip.duration - splitSource),
      };
      const right: EditorClipV2 = {
        ...clip,
        id: newId("clip"),
        title: clip.title ? `${clip.title} · part 2` : "Clip · part 2",
        trimStart: splitSource,
        transition: "none",
      };
      delete right.transitionDuration;
      update((draft) => {
        const index = draft.clips.findIndex((item) => item.id === id);
        const clips = [...draft.clips];
        clips.splice(index, 1, left, right);
        return { ...draft, clips, selectedId: right.id };
      });
    },
    [update],
  );

  const trimClip = useCallback(
    (id: string, patch: ClipTrimPatch) => {
      patchClip(id, patch);
    },
    [patchClip],
  );

  const addTextLayer = useCallback(() => {
    const current = timelineRef.current;
    const total = timelineDuration(current);
    const start = clamp(playheadRef.current, 0, Math.max(0, total - 0.5));
    const layer: EditorTextLayerV2 = {
      id: newId("text"),
      text: "New text",
      start: round(start),
      duration: round(clamp(total - start, 0.5, 3)),
      style: "caption",
      position: "bottom_center",
      size: "md",
    };
    update((draft) => ({
      ...draft,
      textLayers: [...draft.textLayers, layer],
      selectedId: layer.id,
    }));
  }, [update]);

  const patchAudioLayer = useCallback(
    (id: string, patch: Partial<EditorTimelineV2["audioLayers"][number]>) => {
      update((draft) => ({
        ...draft,
        audioLayers: draft.audioLayers.map((layer) =>
          layer.id === id
            ? clampAudioLayerTiming(
                { ...layer, ...patch, id: layer.id },
                timelineDuration(draft),
              )
            : layer,
        ),
      }));
    },
    [update],
  );

  const setCaptions = useCallback(
    (enabled: boolean) => {
      update((draft) => ({ ...draft, captions: { enabled } }));
    },
    [update],
  );

  const addAudioLayer = useCallback(
    (asset: EditorAsset) => {
      const current = timelineRef.current;
      const total = timelineDuration(current);
      const layer = {
        id: newId("audio"),
        name: asset.file_name,
        assetId: asset.id,
        source: "upload" as const,
        start: round(clamp(playheadRef.current, 0, Math.max(0, total - 0.1))),
        duration: round(clamp(asset.duration_seconds ?? total, 0.1, 600)),
        volume: 80,
        kind: "music" as const,
        loop: false,
        fadeIn: 0,
        fadeOut: 0,
        muted: false,
      };
      update((draft) => ({
        ...draft,
        audioLayers: [...draft.audioLayers, layer],
        selectedId: layer.id,
      }));
    },
    [update],
  );

  const addBrandKitMusic = useCallback(
    (kit: { id: string; name: string }) => {
      const layer = brandKitMusicLayer(kit, {
        id: newId("audio"),
        playhead: playheadRef.current,
        totalDuration: timelineDuration(timelineRef.current),
      });
      update((draft) => ({
        ...draft,
        audioLayers: [...draft.audioLayers, layer],
        selectedId: layer.id,
      }));
      toast.success(`${kit.name} music added at the playhead.`);
    },
    [update],
  );

  const addCatalogSfx = useCallback(
    (asset: LibraryAsset) => {
      const layer = catalogSfxLayer(
        {
          id: asset.id,
          title: asset.title,
          durationSeconds:
            typeof asset.media.duration_seconds === "number"
              ? asset.media.duration_seconds
              : null,
        },
        {
          id: newId("audio"),
          playhead: playheadRef.current,
          totalDuration: timelineDuration(timelineRef.current),
        },
      );
      update((draft) => ({
        ...draft,
        audioLayers: [...draft.audioLayers, layer],
        selectedId: layer.id,
      }));
      toast.success(`${asset.title} added to the audio track.`);
    },
    [update],
  );

  // --- save-conflict resolution -------------------------------------------------

  const loadServerVersion = useCallback(() => {
    if (!conflict) return;
    let next: EditorTimelineV2;
    try {
      next = conflict.timeline
        ? timelineFromShots(project.shots, {
            existing: normalizeTimeline(conflict.timeline),
            aspectRatio: project.aspect_ratio,
          })
        : timelineFromShots(project.shots, {
            aspectRatio: project.aspect_ratio,
          });
    } catch {
      next = timelineFromShots(project.shots, {
        aspectRatio: project.aspect_ratio,
      });
    }
    next = { ...next, revision: conflict.revision };
    timelineRef.current = next;
    setTimeline(next);
    revisionRef.current = conflict.revision;
    setRevision(conflict.revision);
    dirtyRef.current = false;
    conflictRef.current = null;
    setConflict(null);
    setSaveError(null);
    setSaveReasons([]);
    setSaveState("saved");
  }, [conflict, project.aspect_ratio, project.shots]);

  const keepLocalVersion = useCallback(() => {
    if (!conflict) return;
    revisionRef.current = conflict.revision;
    setRevision(conflict.revision);
    conflictRef.current = null;
    setConflict(null);
    setSaveError(null);
    dirtyRef.current = true;
    setSaveState("dirty");
    scheduleSave();
  }, [conflict, scheduleSave]);

  // --- project + preview polling ------------------------------------------------

  useEffect(() => {
    mountedRef.current = true;
    const handler = (event: BeforeUnloadEvent) => {
      if (dirtyRef.current) {
        event.preventDefault();
        event.returnValue = "";
      }
    };
    window.addEventListener("beforeunload", handler);
    return () => {
      mountedRef.current = false;
      window.removeEventListener("beforeunload", handler);
      if (saveTimerRef.current) window.clearTimeout(saveTimerRef.current);
    };
  }, []);

  useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | null = null;
    if (!pollNeeded) return;
    async function tick() {
      try {
        const next = await getProject(projectId);
        if (!cancelled) {
          setProject(next);
          setProjectError(null);
        }
      } catch {
        if (!cancelled) {
          setProjectError("The project could not be refreshed. Retrying…");
        }
      }
      if (!cancelled) timer = setTimeout(() => void tick(), PROJECT_POLL_MS);
    }
    timer = setTimeout(() => void tick(), PROJECT_POLL_MS);
    return () => {
      cancelled = true;
      if (timer) clearTimeout(timer);
    };
  }, [pollNeeded, projectId]);

  const refreshProject = useCallback(async () => {
    try {
      const next = await getProject(projectId);
      if (mountedRef.current) {
        setProject(next);
        setProjectError(null);
      }
    } catch {
      if (mountedRef.current) {
        setProjectError("The project could not be refreshed.");
      }
    }
  }, [projectId]);

  // Adopt a newer server document only when this tab has nothing unsaved, so
  // another session's save is never silently overwritten. Unsaved local work
  // keeps winning until the conflict banner is resolved.
  useEffect(() => {
    const serverRevision = project.timeline_revision ?? 0;
    if (
      serverRevision <= revisionRef.current ||
      savingRef.current ||
      dirtyRef.current ||
      conflictRef.current
    ) {
      return;
    }
    if (!project.editor_timeline) return;
    try {
      const doc = normalizeTimeline(project.editor_timeline);
      doc.revision = serverRevision;
      timelineRef.current = doc;
      setTimeline(doc);
      revisionRef.current = serverRevision;
      setRevision(serverRevision);
      setSaveState("saved");
    } catch {
      // Leave the local document alone when the server's is malformed.
    }
  }, [project.timeline_revision, project.editor_timeline]);

  // A newly generated shot becomes a clip without replacing authored trims,
  // text, audio, or order. Intentionally deleted clips stay deleted.
  useEffect(() => {
    if (conflictRef.current || dirtyRef.current) return;
    const current = timelineRef.current;
    const candidate = timelineFromShots(project.shots, {
      existing: current,
      aspectRatio: project.aspect_ratio,
    });
    const filtered = candidate.clips.filter(
      (clip, index) =>
        index < current.clips.length ||
        !removedShotIdsRef.current.has(clip.shotId),
    );
    if (filtered.length > current.clips.length) {
      update((draft) => ({ ...draft, clips: filtered }));
    }
  }, [project.shots, project.aspect_ratio, saveState, update]);

  const previewJobId = previewJob?.id ?? null;
  const previewJobStatus = previewJob?.status ?? null;
  const previewRequestedRef = useRef<string | null>(null);

  useEffect(() => {
    if (
      previewJobId &&
      previewJobStatus === "completed" &&
      previewRequestedRef.current === previewJobId
    ) {
      previewRequestedRef.current = null;
      setPreviewMode("rendered");
    }
  }, [previewJobId, previewJobStatus]);

  useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | null = null;
    if (!previewJobId || !isRenderJobActive(previewJobStatus)) return;
    const jobId = previewJobId;
    async function tick() {
      try {
        const next = await getRenderJob(projectId, jobId);
        if (!cancelled) setPreviewJob(next);
      } catch {
        // Leave the last known status visible; the next tick retries.
      }
      if (!cancelled) timer = setTimeout(() => void tick(), PREVIEW_POLL_MS);
    }
    timer = setTimeout(() => void tick(), PREVIEW_POLL_MS);
    return () => {
      cancelled = true;
      if (timer) clearTimeout(timer);
    };
  }, [previewJobId, previewJobStatus, projectId]);

  useEffect(() => {
    const key = `vividgen:preview-job:${projectId}`;
    const stored = window.sessionStorage.getItem(key);
    if (!stored) return;
    let cancelled = false;
    void getRenderJob(projectId, stored)
      .then((job) => {
        if (!cancelled && job.purpose === "preview") setPreviewJob(job);
      })
      .catch(() => {
        window.sessionStorage.removeItem(key);
      });
    return () => {
      cancelled = true;
    };
  }, [projectId]);

  useEffect(() => {
    let cancelled = false;
    setAssetsLoading(true);
    void listProjectAssets(projectId)
      .then((result) => {
        if (!cancelled) {
          setAssets(result.assets);
          setAssetsError(null);
        }
      })
      .catch(() => {
        if (!cancelled) {
          setAssetsError("Uploaded audio could not be loaded.");
        }
      })
      .finally(() => {
        if (!cancelled) setAssetsLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [projectId]);

  const loadCatalog = useCallback(() => {
    setLibraryLoading(true);
    setLibraryError(null);
    void getAssetLibrary()
      .then((result) => {
        if (mountedRef.current) setLibrary(result);
      })
      .catch(() => {
        if (mountedRef.current) {
          setLibraryError(
            "The built-in asset library could not be loaded. Retry, or upload your own image.",
          );
        }
      })
      .finally(() => {
        if (mountedRef.current) setLibraryLoading(false);
      });
  }, []);

  const loadImages = useCallback(() => {
    setImageAssetsLoading(true);
    void listProjectAssets(projectId, "image")
      .then((result) => {
        if (mountedRef.current) {
          setImageAssets(result.assets);
          setImageAssetsError(null);
        }
      })
      .catch(() => {
        if (mountedRef.current) {
          setImageAssetsError("Your uploaded images could not be loaded.");
        }
      })
      .finally(() => {
        if (mountedRef.current) setImageAssetsLoading(false);
      });
  }, [projectId]);

  useEffect(() => {
    loadCatalog();
  }, [loadCatalog]);

  useEffect(() => {
    loadImages();
  }, [loadImages]);

  // Render jobs are created by the worker, so a successful queue is followed by
  // project polls until a job that did not exist before the request appears.
  useEffect(() => {
    if (!masterRequest) return;
    const watchdog = setTimeout(() => setMasterRequest(null), 180_000);
    return () => clearTimeout(watchdog);
  }, [masterRequest]);

  useEffect(() => {
    if (!masterRequest) return;
    const job = project.latest_render;
    if (
      job &&
      job.id !== masterRequest.previousId &&
      !isRenderJobActive(job.status)
    ) {
      setMasterRequest(null);
    }
  }, [
    masterRequest,
    project.latest_render?.id,
    project.latest_render?.status,
  ]);

  // --- playhead clock -----------------------------------------------------------

  useEffect(() => {
    if (!playing) return;
    let frame = 0;
    let last = performance.now();
    function tick(now: number) {
      const delta = (now - last) / 1000;
      last = now;
      setPlayhead((value) => {
        const next = value + delta;
        if (next >= duration) {
          setPlaying(false);
          return duration;
        }
        return next;
      });
      frame = requestAnimationFrame(tick);
    }
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [playing, duration]);

  useEffect(() => {
    if (playhead > duration) setPlayhead(Math.max(0, duration));
  }, [duration, playhead]);

  function togglePlay() {
    if (!playing && playhead >= duration - 0.01) setPlayhead(0);
    setPlaying((value) => !value);
  }

  // --- render actions -----------------------------------------------------------

  async function renderPreview() {
    setPreviewBusy(true);
    setPreviewError(null);
    setPreviewNotice(null);
    const saved = await flushSave();
    if (!saved) {
      setPreviewError(
        conflictRef.current
          ? "Resolve the save conflict before rendering a preview."
          : "Your latest changes are not saved yet. Try again once saving succeeds.",
      );
      setPreviewBusy(false);
      return;
    }
    const result = await queuePreviewRender(projectId);
    if (!result.ok) {
      setPreviewError(
        [result.message, result.reason ? `Reason: ${result.reason}` : null]
          .filter(Boolean)
          .join(" "),
      );
      setPreviewBusy(false);
      return;
    }
    setPreviewMaxSeconds(result.job.preview_max_seconds);
    const accepted = result.job;
    const initial: EditorRenderJob = {
      id: accepted.render_job_id,
      purpose: "preview",
      status: accepted.status,
      step: "queued",
      progress: 0,
      timeline_revision: revisionRef.current,
      shot_versions: shotVersions,
      output_url: null,
      duration_seconds: null,
      truncated: false,
      error: null,
      created_at: new Date().toISOString(),
      started_at: null,
      completed_at: null,
    };
    setPreviewJob(initial);
    previewRequestedRef.current = accepted.render_job_id;
    window.sessionStorage.setItem(
      `vividgen:preview-job:${projectId}`,
      accepted.render_job_id,
    );
    setPreviewNotice(accepted.message);
    setPreviewBusy(false);
  }

  async function renderMaster() {
    setMasterBusy(true);
    setMasterError(null);
    const saved = await flushSave();
    if (!saved) {
      setMasterError(
        conflictRef.current
          ? "Resolve the save conflict before rendering the video."
          : "Your latest changes are not saved yet. Try again once saving succeeds.",
      );
      setMasterBusy(false);
      return;
    }
    const result = await requestEditorRender(projectId);
    if (!result.ok) {
      setMasterError(
        [result.message, ...result.reasons].filter(Boolean).join(" "),
      );
      setMasterBusy(false);
      return;
    }
    setMasterRequest({
      previousId: project.latest_render?.id ?? null,
      at: Date.now(),
    });
    toast.success("Rendering the edited video. Your previous video stays available until this one succeeds.");
    setMasterBusy(false);
    void refreshProject();
  }

  const renderDisabledReason = lockedShotIds.size
    ? "Some clips do not have a completed shot yet."
    : timeline.clips.length === 0
      ? "Add at least one clip before rendering."
      : null;

  const saveLabel =
    saveState === "saving"
      ? "Saving…"
      : saveState === "dirty"
        ? "Unsaved changes"
        : saveState === "error"
          ? "Not saved"
          : "All changes saved";

  return (
    <div className="space-y-4" data-testid="editor-workspace">
      <header className="studio-workspace-head">
        <div className="studio-workspace-ident">
          <Link href={`/projects/${projectId}`} className="studio-ws-btn">
            <ArrowLeft aria-hidden="true" className="size-4" />
            Storyboard
          </Link>
          <span className="studio-workspace-sep">/</span>
          <Clapperboard aria-hidden="true" className="text-muted-foreground size-4 shrink-0" />
          <div className="min-w-0">
            <h1 className="font-display truncate text-lg leading-[22px] font-semibold tracking-tight normal-case">
              {project.title}
            </h1>
            <span className="studio-group-sub" data-testid="editor-revision">
              Timeline · {timeline.clips.length} clip
              {timeline.clips.length === 1 ? "" : "s"} · rev {revision}
            </span>
          </div>
          <span
            className={cn(
              "studio-stat-pill",
              saveState === "saved" && "text-success",
              saveState === "dirty" && "text-warning",
              saveState === "error" && "text-destructive",
            )}
            data-testid="editor-save-status"
          >
            {saveState === "saving" && <Loader2 className="size-3 animate-spin" />}
            {saveLabel}
          </span>
        </div>
        {/* Frame grammar (multi_track_video_timeline_sequence_editor): the
            command ribbon carries real transport controls and a timecode in
            the centre, with the save state and navigation on the right. No
            frame-accurate SMPTE rate is claimed — the project contract has no
            frame rate — so the readout is the real playhead/duration. */}
        <div className="studio-editor-transport" role="group" aria-label="Preview transport">
          <button
            type="button"
            className="studio-ws-btn"
            onClick={() => {
              setPlaying(false);
              setPlayhead(0);
            }}
            aria-label="Jump to start"
          >
            <SkipBack className="size-4" aria-hidden="true" />
          </button>
          <button
            type="button"
            className="studio-ws-btn"
            onClick={() => {
              setPlaying(false);
              setPlayhead((current) => clamp(current - 1, 0, duration));
            }}
            aria-label="Back one second"
          >
            <StepBack className="size-4" aria-hidden="true" />
          </button>
          <button
            type="button"
            className="studio-ws-btn is-primary"
            onClick={togglePlay}
            aria-label={playing ? "Pause preview" : "Play preview"}
          >
            {playing ? (
              <Pause className="size-4" aria-hidden="true" />
            ) : (
              <Play className="size-4" aria-hidden="true" />
            )}
          </button>
          <button
            type="button"
            className="studio-ws-btn"
            onClick={() => {
              setPlaying(false);
              setPlayhead((current) => clamp(current + 1, 0, duration));
            }}
            aria-label="Forward one second"
          >
            <StepForward className="size-4" aria-hidden="true" />
          </button>
          <button
            type="button"
            className="studio-ws-btn"
            onClick={() => {
              setPlaying(false);
              setPlayhead(duration);
            }}
            aria-label="Jump to end"
          >
            <SkipForward className="size-4" aria-hidden="true" />
          </button>
          <span className="studio-editor-timecode" aria-live="off">
            {formatTimecode(playhead)}
            <span aria-hidden="true"> / </span>
            <span className="sr-only"> of </span>
            {formatTimecode(duration)}
          </span>
        </div>
        <div className="studio-workspace-actions">
          <Link href={`/projects/${projectId}`} className="studio-ws-btn">
            Storyboard
          </Link>
        </div>
      </header>

      {conflict && (
        <div
          role="alert"
          className="border-warning/40 bg-warning/5 space-y-3 rounded-xl border p-4"
          data-testid="editor-conflict"
        >
          <div className="flex items-start gap-2">
            <TriangleAlert className="text-warning mt-0.5 size-4 shrink-0" />
            <div>
              <p className="text-sm font-medium">This project changed in another session</p>
              <p className="text-muted-foreground mt-1 text-xs">
                {conflict.message} Your edits are still here. Load the newer version or
                keep yours and save over it.
              </p>
            </div>
          </div>
          <div className="flex flex-wrap gap-2">
            <Button size="sm" onClick={loadServerVersion}>
              Load latest
            </Button>
            <Button size="sm" variant="outline" onClick={keepLocalVersion}>
              Keep my changes
            </Button>
          </div>
        </div>
      )}

      {saveState === "error" && !conflict && saveError && (
        <div
          role="alert"
          className="border-destructive/40 bg-destructive/5 space-y-2 rounded-xl border p-4"
          data-testid="editor-save-error"
        >
          <p className="text-sm font-medium">Your last changes were not saved</p>
          <p className="text-muted-foreground text-xs">{saveError}</p>
          {saveReasons.length > 0 && (
            <ul className="text-muted-foreground list-disc space-y-0.5 pl-4 text-xs">
              {saveReasons.slice(0, 6).map((reason) => (
                <li key={reason}>{reason}</li>
              ))}
            </ul>
          )}
          <Button size="sm" variant="outline" onClick={() => void flushRef.current()}>
            Retry save
          </Button>
        </div>
      )}

      {projectError && (
        <p className="text-amber-600 dark:text-amber-400 text-xs" role="status">
          {projectError}
        </p>
      )}

      <div className="studio-editor-grid">
        <aside className="studio-editor-side is-left">
          <AssetLibrary
            projectId={projectId}
            durationSeconds={duration}
            library={library}
            libraryLoading={libraryLoading}
            libraryError={libraryError}
            onReloadCatalog={loadCatalog}
            images={imageAssets}
            imagesLoading={imageAssetsLoading}
            imagesError={imageAssetsError}
            onReloadImages={loadImages}
            onInsert={addAssetLayer}
            disabledReason={
              duration > 0
                ? null
                : "Add or generate a clip before placing an overlay."
            }
          />
        </aside>
        <div className="studio-editor-main">
          <PreviewCanvas
            timeline={timeline}
            shots={Object.fromEntries(shotsById)}
            assets={assets}
            assetUrls={assetUrls}
            assetLabels={assetLabels}
            playhead={playhead}
            playing={playing}
            duration={duration}
            mode={previewMode}
            onModeChange={setPreviewMode}
            onTogglePlay={togglePlay}
            onScrub={(seconds) => {
              setPlaying(false);
              setPlayhead(clamp(seconds, 0, duration));
            }}
            renderedPreview={previewJob}
            renderedPreviewStale={previewStale}
            previewMaxSeconds={previewMaxSeconds}
          />
          <TimelinePanel
            projectId={projectId}
            timeline={timeline}
            selectedId={timeline.selectedId}
            playhead={playhead}
            playing={playing}
            lockedShotIds={lockedShotIds}
            shotThumbnails={shotThumbnails}
            onSelect={selectLayer}
            onScrub={(seconds) => {
              setPlaying(false);
              setPlayhead(clamp(seconds, 0, duration));
            }}
            onTogglePlay={togglePlay}
            onMove={moveClip}
            onReorder={reorderClip}
            onTrim={trimClip}
            onSplit={splitClip}
            onRemove={removeLayer}
            zoom={timeline.zoom}
            onZoom={setZoom}
          />
          <p className="studio-group-sub">
            Playhead {playhead.toFixed(2)}s · video {duration.toFixed(2)}s
            {layerEnd > duration + 0.05
              ? ` · layers run to ${layerEnd.toFixed(2)}s, past the video end`
              : ""}
            . The preview is approximate; the rendered preview is the FFmpeg result.
          </p>
        </div>

        <aside className="studio-editor-side is-right">
          <Inspector
            projectId={projectId}
            project={project}
            timeline={timeline}
            selectedClip={selectedClip}
            selectedText={selectedText}
            selectedAsset={selectedAsset}
            assetLabels={assetLabels}
            assetPosition={selectedAssetIndex}
            assetCount={timeline.assetLayers.length}
            durationSeconds={duration}
            captionsAvailable={project.captions_available ?? false}
            lockedShotIds={lockedShotIds}
            onSelect={selectLayer}
            onPatchClip={patchClip}
            onPatchText={patchTextLayer}
            onPatchAsset={patchAsset}
            onMoveAsset={moveAsset}
            onRemoveLayer={removeLayer}
            onAddText={addTextLayer}
            onToggleCaptions={setCaptions}
            onProjectChanged={refreshProject}
          />
          <AudioPanel
            projectId={projectId}
            timeline={timeline}
            selectedLayer={selectedAudio}
            assets={assets}
            assetsLoading={assetsLoading}
            assetsError={assetsError}
            library={library}
            libraryLoading={libraryLoading}
            onLoadLibrary={loadCatalog}
            durationSeconds={duration}
            onReloadAssets={() => {
              setAssetsLoading(true);
              void listProjectAssets(projectId)
                .then((result) => {
                  setAssets(result.assets);
                  setAssetsError(null);
                })
                .catch(() => setAssetsError("Uploaded audio could not be loaded."))
                .finally(() => setAssetsLoading(false));
            }}
            onAddAsset={addAudioLayer}
            onAddBrandKit={addBrandKitMusic}
            onAddCatalogSfx={addCatalogSfx}
            onPatchLayer={patchAudioLayer}
            onRemoveLayer={removeLayer}
            onSelectLayer={selectLayer}
          />
          <RenderPanel
            project={project}
            durationSeconds={duration}
            revision={revision}
            renderedRevision={renderedRevision}
            staleReasons={staleReasons}
            masterRender={masterRender}
            masterBusy={masterBusy}
            masterWaiting={Boolean(masterRequest)}
            masterError={masterError}
            onRenderMaster={() => void renderMaster()}
            renderDisabledReason={renderDisabledReason}
            previewJob={previewJob}
            previewStale={previewStale}
            previewBusy={previewBusy}
            previewError={previewError}
            previewNotice={previewNotice}
            previewMaxSeconds={previewMaxSeconds}
            onRenderPreview={() => void renderPreview()}
          />
        </aside>
      </div>

      {project.current_production_id && (
        <details className="rounded-xl border bg-card">
          <summary className="cursor-pointer list-none px-4 py-3 text-sm font-medium [&::-webkit-details-marker]:hidden">
            Production details
            <span className="text-muted-foreground ml-2 text-xs font-normal">
              budget and task graph
            </span>
          </summary>
          <div className="space-y-4 border-t p-4">
            <ProductionBudgetPanel productionId={project.current_production_id} />
            <ProductionDagPanel
              productionId={project.current_production_id}
              active={["generating", "assembling"].includes(project.status)}
            />
          </div>
        </details>
      )}
    </div>
  );
}
