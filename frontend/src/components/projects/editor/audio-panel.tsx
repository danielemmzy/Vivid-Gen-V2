"use client";

import { Loader2, Music, Trash2, Upload } from "lucide-react";
import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";
import { toast } from "sonner";
import { listBrandKits } from "~/actions/brand-kits";
import type { BrandKit } from "~/actions/brand-kits";
import { registerProjectAsset } from "~/actions/projects";
import type {
  AssetLibraryResponse,
  EditorAsset,
  LibraryAsset,
} from "~/actions/projects";
import { Button } from "~/components/ui/button";
import { Input } from "~/components/ui/input";
import { Label } from "~/components/ui/label";
import { Switch } from "~/components/ui/switch";
import { useDirectUpload } from "~/hooks/use-direct-upload";
import type { EditorAudioLayerV2, EditorTimelineV2 } from "./types";

function probeDuration(file: File): Promise<number | null> {
  return new Promise((resolve) => {
    const url = URL.createObjectURL(file);
    const audio = new Audio();
    const finish = (value: number | null) => {
      URL.revokeObjectURL(url);
      resolve(value);
    };
    audio.preload = "metadata";
    audio.onloadedmetadata = () =>
      finish(Number.isFinite(audio.duration) ? audio.duration : null);
    audio.onerror = () => finish(null);
    audio.src = url;
  });
}

function timecode(value: number) {
  const safe = Number.isFinite(value) ? Math.max(0, value) : 0;
  return `${Math.floor(safe / 60)}:${Math.floor(safe % 60)
    .toString()
    .padStart(2, "0")}`;
}

const SOURCE_LABELS: Record<EditorAudioLayerV2["source"], string> = {
  upload: "Uploaded",
  brand_kit: "From brand kit",
  library: "From library",
};

/**
 * Brand-kit music and catalog SFX are resolved by the backend from their own
 * records, so they are not expected in the project's uploaded-asset list.
 * Catalog ids arrive as `lib_*` (manifest) or `library:*` (legacy/editor form).
 */
function isExternalAudioReference(reference: string) {
  return (
    reference.startsWith("brandkit:") ||
    reference.startsWith("library:") ||
    reference.startsWith("lib_")
  );
}

export interface AudioPanelProps {
  projectId: string;
  timeline: EditorTimelineV2;
  selectedLayer: EditorAudioLayerV2 | null;
  assets: EditorAsset[];
  assetsLoading: boolean;
  assetsError: string | null;
  /** Curated catalog: only its audio entries belong in this panel. */
  library: AssetLibraryResponse | null;
  libraryLoading: boolean;
  onLoadLibrary: () => void;
  durationSeconds: number;
  onReloadAssets: () => void;
  onAddAsset: (asset: EditorAsset) => void;
  onAddBrandKit: (kit: { id: string; name: string }) => void;
  onAddCatalogSfx: (asset: LibraryAsset) => void;
  onPatchLayer: (id: string, patch: Partial<EditorAudioLayerV2>) => void;
  onRemoveLayer: (id: string) => void;
  onSelectLayer: (id: string) => void;
}

export function AudioPanel({
  projectId,
  timeline,
  selectedLayer,
  assets,
  assetsLoading,
  assetsError,
  library,
  libraryLoading,
  onLoadLibrary,
  durationSeconds,
  onReloadAssets,
  onAddAsset,
  onAddBrandKit,
  onAddCatalogSfx,
  onPatchLayer,
  onRemoveLayer,
  onSelectLayer,
}: AudioPanelProps) {
  const { upload, uploading } = useDirectUpload();
  const inputRef = useRef<HTMLInputElement>(null);
  const [working, setWorking] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [brandKits, setBrandKits] = useState<BrandKit[]>([]);
  const [kitsLoading, setKitsLoading] = useState(true);
  const [kitsError, setKitsError] = useState<string | null>(null);
  const [kitsReloadToken, setKitsReloadToken] = useState(0);
  const busy = working || uploading;
  const assetById = new Map(assets.map((asset) => [asset.id, asset]));
  const selectedReference = selectedLayer?.assetId ?? "";
  const selectedMissing =
    Boolean(selectedLayer) &&
    !isExternalAudioReference(selectedReference) &&
    !assetById.has(selectedReference);

  // Only audio entries belong here; the visual catalog is the asset panel's job.
  const catalogSounds = useMemo(
    () =>
      (library?.assets ?? []).filter(
        (asset) => asset.render_kind === "audio" && !asset.deprecated,
      ),
    [library],
  );

  useEffect(() => {
    let cancelled = false;
    setKitsLoading(true);
    listBrandKits()
      .then((result) => {
        if (cancelled) return;
        // Only kits with a default music track can be referenced by a layer;
        // the backend rejects `brandkit:{id}:music` for a kit without one.
        setBrandKits(
          result.brand_kits.filter((kit) => Boolean(kit.default_music_url)),
        );
        setKitsError(null);
      })
      .catch(() => {
        if (!cancelled) setKitsError("Brand kit music could not be loaded.");
      })
      .finally(() => {
        if (!cancelled) setKitsLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [kitsReloadToken]);

  async function handleFile(file: File | undefined) {
    if (!file) return;
    if (!file.type.startsWith("audio/")) {
      setUploadError("Choose an audio file (MP3, WAV, M4A, AAC, or OGG).");
      if (inputRef.current) inputRef.current.value = "";
      return;
    }
    setWorking(true);
    setUploadError(null);
    try {
      const duration = await probeDuration(file);
      const key = await upload(file, "projectAudio");
      await registerProjectAsset(projectId, {
        key,
        file_name: file.name,
        mime_type: file.type,
        duration_seconds: duration && duration > 0 ? duration : undefined,
      });
      onReloadAssets();
      toast.success(
        "Audio uploaded. Add it to the timeline when you're ready.",
      );
    } catch (error) {
      setUploadError(
        error instanceof Error
          ? error.message
          : "This audio file could not be uploaded.",
      );
    } finally {
      setWorking(false);
      if (inputRef.current) inputRef.current.value = "";
    }
  }

  return (
    <section className="bg-card rounded-xl border" aria-label="Audio">
      <div className="flex items-center justify-between gap-2 border-b px-3 py-2">
        <h2 className="flex items-center gap-2 text-sm font-medium">
          <Music className="text-muted-foreground size-4" aria-hidden />
          Audio
        </h2>
        <span className="text-muted-foreground text-[11px]">
          {timeline.audioLayers.length} track
          {timeline.audioLayers.length === 1 ? "" : "s"}
        </span>
      </div>

      <div className="space-y-3 p-3">
        <div className="flex flex-wrap items-center gap-2">
          <input
            ref={inputRef}
            type="file"
            accept="audio/mpeg,audio/mp3,audio/wav,audio/x-wav,audio/mp4,audio/aac,audio/ogg,audio/x-m4a"
            className="sr-only"
            id="audio-upload"
            onChange={(event) => void handleFile(event.target.files?.[0])}
          />
          <Button
            size="sm"
            variant="outline"
            disabled={busy}
            onClick={() => inputRef.current?.click()}
          >
            {busy ? <Loader2 className="animate-spin" /> : <Upload />}
            {busy ? "Uploading…" : "Upload audio"}
          </Button>
          <span className="text-muted-foreground text-[11px]">
            MP3, WAV, M4A, AAC, or OGG.
          </span>
        </div>
        {uploadError && (
          <p className="text-destructive text-xs">{uploadError}</p>
        )}
        {assetsError && (
          <div className="space-y-1">
            <p className="text-destructive text-xs">{assetsError}</p>
            <Button size="xs" variant="ghost" onClick={onReloadAssets}>
              Retry
            </Button>
          </div>
        )}

        <div className="space-y-1">
          <p className="text-xs font-medium">Project audio</p>
          {assetsLoading ? (
            <p className="text-muted-foreground text-xs">
              Loading uploaded audio…
            </p>
          ) : assets.length === 0 ? (
            <p className="text-muted-foreground text-[11px]">
              No uploaded audio yet. Generated music and voice tracks are part
              of the production and are used unless a timeline track replaces
              them.
            </p>
          ) : (
            <div className="max-h-40 space-y-1 overflow-y-auto">
              {assets.map((asset) => (
                <div
                  key={asset.id}
                  className="flex items-center justify-between gap-2 rounded-md border px-2 py-1.5"
                >
                  <div className="min-w-0">
                    <p className="truncate text-xs">{asset.file_name}</p>
                    <p className="text-muted-foreground text-[11px]">
                      {asset.duration_seconds != null
                        ? timecode(asset.duration_seconds)
                        : "length unknown"}
                    </p>
                  </div>
                  <Button
                    size="xs"
                    variant="outline"
                    onClick={() => onAddAsset(asset)}
                  >
                    Add
                  </Button>
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="space-y-1 border-t pt-3">
          <p className="text-xs font-medium">Library sounds</p>
          {libraryLoading ? (
            <p className="text-muted-foreground text-xs" role="status">
              Loading built-in sounds…
            </p>
          ) : catalogSounds.length === 0 ? (
            <div className="space-y-1">
              <p className="text-muted-foreground text-[11px]">
                No built-in sounds are installed in this build.
              </p>
              <Button size="xs" variant="ghost" onClick={onLoadLibrary}>
                Reload
              </Button>
            </div>
          ) : (
            <div
              className="max-h-40 space-y-1 overflow-y-auto"
              data-testid="catalog-sounds"
            >
              {catalogSounds.map((sound) => (
                <div
                  key={sound.id}
                  className="flex items-center justify-between gap-2 rounded-md border px-2 py-1.5"
                  title={[
                    sound.title,
                    sound.tags.length > 0
                      ? `tags: ${sound.tags.join(", ")}`
                      : null,
                    sound.license.kind === "original"
                      ? `Original · ${sound.license.attribution ?? "Vivid Gen"}`
                      : sound.license.kind,
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                >
                  <div className="min-w-0">
                    <p className="truncate text-xs">{sound.title}</p>
                    <p className="text-muted-foreground text-[11px]">
                      {sound.media.duration_seconds != null
                        ? `${sound.media.duration_seconds.toFixed(2)} s`
                        : "length unknown"}
                      {sound.locked ? " · quote required" : ""}
                      {sound.license.kind === "original"
                        ? " · Original"
                        : ` · ${sound.license.kind}`}
                    </p>
                  </div>
                  <Button
                    size="xs"
                    variant="outline"
                    disabled={sound.locked}
                    onClick={() => onAddCatalogSfx(sound)}
                    aria-label={`Add ${sound.title} sound effect`}
                  >
                    Add
                  </Button>
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="space-y-1 border-t pt-3">
          <p className="text-xs font-medium">Brand kit music</p>
          {kitsLoading ? (
            <p className="text-muted-foreground text-xs">Loading brand kits…</p>
          ) : kitsError ? (
            <div className="space-y-1">
              <p className="text-destructive text-xs">{kitsError}</p>
              <Button
                size="xs"
                variant="ghost"
                onClick={() => setKitsReloadToken((token) => token + 1)}
              >
                Retry
              </Button>
            </div>
          ) : brandKits.length === 0 ? (
            <p className="text-muted-foreground text-[11px]">
              No brand kit has a default music track yet. Add one in{" "}
              <Link href="/brand-kits" className="underline underline-offset-2">
                Brand kits
              </Link>{" "}
              and it appears here.
            </p>
          ) : (
            <div className="max-h-40 space-y-1 overflow-y-auto">
              {brandKits.map((kit) => (
                <div
                  key={kit.id}
                  className="flex items-center justify-between gap-2 rounded-md border px-2 py-1.5"
                >
                  <p className="min-w-0 truncate text-xs">{kit.name}</p>
                  <Button
                    size="xs"
                    variant="outline"
                    onClick={() =>
                      onAddBrandKit({ id: kit.id, name: kit.name })
                    }
                    aria-label={`Add ${kit.name} music`}
                  >
                    Add
                  </Button>
                </div>
              ))}
            </div>
          )}
        </div>

        {timeline.audioLayers.length > 0 && (
          <div className="space-y-1 border-t pt-3">
            <p className="text-xs font-medium">Timeline tracks</p>
            {timeline.audioLayers.map((layer) => {
              const reference = layer.assetId ?? "";
              // Brand-kit and catalog references are resolved by the backend
              // from their own records, so they are not expected to appear in
              // the project's uploaded-asset list.
              const missing =
                !isExternalAudioReference(reference) &&
                !assetById.has(reference);
              return (
                <div
                  key={layer.id}
                  className="flex items-center justify-between gap-2 rounded-md border px-2 py-1.5"
                >
                  <button
                    type="button"
                    className="min-w-0 flex-1 text-left text-xs hover:underline"
                    onClick={() => onSelectLayer(layer.id)}
                  >
                    <span className="block truncate">
                      {layer.name || "Audio track"}
                    </span>
                    <span className="text-muted-foreground text-[11px]">
                      {timecode(layer.start)} →{" "}
                      {timecode(layer.start + layer.duration)}
                      {layer.muted ? " · muted" : ` · ${layer.volume}%`}
                    </span>
                    {missing && (
                      <span className="block text-[11px] text-amber-600 dark:text-amber-400">
                        file unavailable
                      </span>
                    )}
                  </button>
                  <Button
                    size="icon-xs"
                    variant="ghost"
                    aria-label="Remove audio track"
                    onClick={() => onRemoveLayer(layer.id)}
                  >
                    <Trash2 />
                  </Button>
                </div>
              );
            })}
          </div>
        )}

        {selectedLayer && (
          <div className="space-y-3 border-t pt-3">
            <div className="flex items-center justify-between gap-2">
              <p className="truncate text-xs font-medium">
                {selectedLayer.name}
              </p>
              <span className="text-muted-foreground text-[11px]">
                {SOURCE_LABELS[selectedLayer.source] ?? selectedLayer.source}
              </span>
            </div>
            {selectedMissing && (
              <p className="text-[11px] text-amber-600 dark:text-amber-400">
                This track&apos;s file is not available in the project&apos;s
                audio assets. The render will fail validation rather than
                silently drop it.
              </p>
            )}
            <div className="grid grid-cols-2 gap-2">
              <div className="space-y-1">
                <Label htmlFor="audio-start" className="text-xs">
                  Starts at (s)
                </Label>
                <Input
                  id="audio-start"
                  type="number"
                  min={0}
                  max={Math.max(0, durationSeconds)}
                  step={0.1}
                  value={selectedLayer.start}
                  onChange={(event) =>
                    onPatchLayer(selectedLayer.id, {
                      start: Number(event.target.value),
                    })
                  }
                />
              </div>
              <div className="space-y-1">
                <Label htmlFor="audio-duration" className="text-xs">
                  Length (s)
                </Label>
                <Input
                  id="audio-duration"
                  type="number"
                  min={0.1}
                  max={600}
                  step={0.1}
                  value={selectedLayer.duration}
                  onChange={(event) =>
                    onPatchLayer(selectedLayer.id, {
                      duration: Number(event.target.value),
                    })
                  }
                />
              </div>
            </div>
            <div className="space-y-1">
              <Label htmlFor="audio-volume" className="text-xs">
                Volume · {selectedLayer.volume}%
              </Label>
              <input
                id="audio-volume"
                type="range"
                min={0}
                max={100}
                step={1}
                value={selectedLayer.volume}
                onChange={(event) =>
                  onPatchLayer(selectedLayer.id, {
                    volume: Number(event.target.value),
                  })
                }
                className="accent-foreground w-full"
              />
            </div>
            <div className="grid grid-cols-2 gap-2">
              <div className="space-y-1">
                <Label htmlFor="audio-fade-in" className="text-xs">
                  Fade in (s)
                </Label>
                <Input
                  id="audio-fade-in"
                  type="number"
                  min={0}
                  max={selectedLayer.duration}
                  step={0.1}
                  value={selectedLayer.fadeIn ?? 0}
                  onChange={(event) =>
                    onPatchLayer(selectedLayer.id, {
                      fadeIn: Number(event.target.value),
                    })
                  }
                />
              </div>
              <div className="space-y-1">
                <Label htmlFor="audio-fade-out" className="text-xs">
                  Fade out (s)
                </Label>
                <Input
                  id="audio-fade-out"
                  type="number"
                  min={0}
                  max={selectedLayer.duration}
                  step={0.1}
                  value={selectedLayer.fadeOut ?? 0}
                  onChange={(event) =>
                    onPatchLayer(selectedLayer.id, {
                      fadeOut: Number(event.target.value),
                    })
                  }
                />
              </div>
            </div>
            <div className="flex flex-wrap items-center gap-4">
              <label className="flex items-center gap-2 text-xs">
                <Switch
                  size="sm"
                  checked={Boolean(selectedLayer.muted)}
                  onCheckedChange={(checked) =>
                    onPatchLayer(selectedLayer.id, { muted: checked })
                  }
                  aria-label="Mute this track"
                />
                Mute
              </label>
              <label className="flex items-center gap-2 text-xs">
                <Switch
                  size="sm"
                  checked={Boolean(selectedLayer.loop)}
                  onCheckedChange={(checked) =>
                    onPatchLayer(selectedLayer.id, { loop: checked })
                  }
                  aria-label="Loop this track"
                />
                Loop
              </label>
            </div>
            {selectedLayer.start + selectedLayer.duration >
              durationSeconds + 0.05 && (
              <p className="text-muted-foreground text-[11px]">
                This track runs{" "}
                {timecode(
                  selectedLayer.start +
                    selectedLayer.duration -
                    durationSeconds,
                )}{" "}
                past the last clip. The rendered video ends with the clips, so
                that tail is not included.
              </p>
            )}
          </div>
        )}
      </div>
    </section>
  );
}
