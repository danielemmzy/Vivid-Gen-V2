"use client";

import { ImagePlus, Loader2, Lock, Search, Upload } from "lucide-react";
import { useMemo, useRef, useState } from "react";
import { toast } from "sonner";
import { registerProjectAsset } from "~/actions/projects";
import type {
  AssetLibraryResponse,
  EditorAsset,
  LibraryAsset,
} from "~/actions/projects";
import { Button } from "~/components/ui/button";
import { Input } from "~/components/ui/input";
import { Label } from "~/components/ui/label";
import { useDirectUpload } from "~/hooks/use-direct-upload";
import { cn } from "~/lib/utils";
import type { OverlayPosition, SizePreset } from "./types";

const CATEGORY_LABEL: Record<string, string> = {
  images_backgrounds: "Backgrounds",
  icons_stickers: "Icons",
  badges_cta: "Badges",
  frames_borders: "Frames",
  titles_lower_thirds: "Titles",
  three_d: "3D-style",
  overlays_effects: "Effects",
  music_sfx: "SFX",
};

export interface AssetInsertTextSlot {
  position: OverlayPosition;
  size: SizePreset;
  maxChars: number;
}

export interface AssetInsert {
  assetId: string;
  title: string;
  position: OverlayPosition;
  size: SizePreset;
  opacity: number;
  /**
   * Set when the asset is a `text_plate`: the plate is a blank title band and
   * is only usable together with a text layer placed at this slot.
   */
  textSlot?: AssetInsertTextSlot | null;
}

export interface AssetLibraryProps {
  projectId: string;
  durationSeconds: number;
  library: AssetLibraryResponse | null;
  libraryLoading: boolean;
  libraryError: string | null;
  onReloadCatalog: () => void;
  images: EditorAsset[];
  imagesLoading: boolean;
  imagesError: string | null;
  onReloadImages: () => void;
  onInsert: (asset: AssetInsert) => void;
  disabledReason?: string | null;
}

/**
 * The editor's asset panel: curated catalog + the user's uploaded overlay
 * images, both inserted as `assetLayers`. Every insert is a server-validated
 * id (catalog id or project asset id) — the client never sends a raw S3 key.
 */
export function AssetLibrary({
  projectId,
  durationSeconds,
  library,
  libraryLoading,
  libraryError,
  onReloadCatalog,
  images,
  imagesLoading,
  imagesError,
  onReloadImages,
  onInsert,
  disabledReason,
}: AssetLibraryProps) {
  const [category, setCategory] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [tab, setTab] = useState<"library" | "uploads">("library");
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const {
    upload,
    uploading: putInFlight,
    progress: uploadProgress,
    stage: uploadStage,
  } = useDirectUpload();

  const premium = library?.entitlement.premium_assets ?? false;
  // Curated audio is inserted from the Audio panel (it becomes an `audioLayers`
  // entry, not an `assetLayers` one), so it is excluded here rather than
  // offered as an overlay that the server would reject.
  const visualAssets = useMemo(
    () =>
      (library?.assets ?? []).filter((asset) => asset.render_kind !== "audio"),
    [library],
  );
  const soundCount = (library?.assets.length ?? 0) - visualAssets.length;
  const categories = useMemo(
    () =>
      (library?.categories ?? []).filter(
        (entry) => entry.count > 0 && entry.key !== "music_sfx",
      ),
    [library],
  );
  const catalogEmpty = visualAssets.length === 0 && !query && !category;
  // Filtering is local: the catalog is 38 entries and one unfiltered load keeps
  // the Audio panel's sound list intact while the image panel is narrowed.
  // The needle matches title, category, and tags exactly like the API's search.
  const filteredVisual = useMemo(() => {
    const needle = query.trim().toLowerCase();
    return visualAssets.filter((asset) => {
      if (category && asset.category !== category) return false;
      if (!needle) return true;
      return [asset.title, asset.category, ...asset.tags]
        .join(" ")
        .toLowerCase()
        .includes(needle);
    });
  }, [category, query, visualAssets]);
  const busy = uploading || putInFlight;

  function applyFilters(nextCategory: string | null, nextQuery: string) {
    setCategory(nextCategory);
    setQuery(nextQuery);
  }

  function insertCatalog(asset: LibraryAsset) {
    const plate =
      asset.text_slot && asset.capabilities.includes("text_plate")
        ? {
            position: asset.text_slot.position as OverlayPosition,
            size: asset.text_slot.size as SizePreset,
            maxChars: asset.text_slot.max_chars,
          }
        : null;
    onInsert({
      assetId: asset.id,
      title: asset.title,
      position: (asset.defaults.position as OverlayPosition) ?? "bottom_right",
      size: (asset.defaults.size as SizePreset) ?? "md",
      opacity:
        typeof asset.defaults.opacity === "number" ? asset.defaults.opacity : 1,
      textSlot: plate,
    });
  }

  async function handleFile(file: File | undefined) {
    if (!file) return;
    if (!["image/png", "image/jpeg", "image/webp"].includes(file.type)) {
      setUploadError("Choose a PNG, JPG, or WebP image.");
      if (inputRef.current) inputRef.current.value = "";
      return;
    }
    if (file.size > 8 * 1024 * 1024) {
      setUploadError("Choose an image smaller than 8 MB.");
      if (inputRef.current) inputRef.current.value = "";
      return;
    }
    setUploading(true);
    setUploadError(null);
    try {
      const key = await upload(file, "project-image");
      await registerProjectAsset(projectId, {
        key,
        file_name: file.name,
        mime_type: file.type,
        kind: "image",
      });
      onReloadImages();
      setTab("uploads");
      toast.success("Image added. Insert it as an overlay when you're ready.");
    } catch (error) {
      setUploadError(
        error instanceof Error
          ? error.message
          : "This image could not be uploaded.",
      );
    } finally {
      setUploading(false);
      if (inputRef.current) inputRef.current.value = "";
    }
  }

  return (
    <section
      className="bg-card rounded-xl border"
      aria-label="Assets library"
      data-testid="asset-library"
    >
      <div className="flex items-center justify-between gap-2 border-b px-3 py-2">
        <h2 className="flex items-center gap-2 text-sm font-medium">
          <ImagePlus className="text-muted-foreground size-4" aria-hidden />
          Assets
        </h2>
        <span className="text-muted-foreground text-[11px]">
          {tab === "library"
            ? `${filteredVisual.length} available${soundCount > 0 ? ` · ${soundCount} sounds` : ""}`
            : `${images.length} uploaded`}
        </span>
      </div>

      <div className="space-y-3 p-3">
        <div
          className="flex gap-1 rounded-lg border p-0.5"
          role="tablist"
          aria-label="Asset source"
        >
          {(
            [
              ["library", "Built-in"],
              ["uploads", "Your images"],
            ] as const
          ).map(([value, label]) => (
            <button
              key={value}
              type="button"
              role="tab"
              aria-selected={tab === value}
              onClick={() => setTab(value)}
              className={cn(
                "flex-1 rounded-md px-2 py-1 text-xs font-medium transition-colors",
                "focus-visible:ring-ring focus-visible:ring-2 focus-visible:outline-none",
                tab === value
                  ? "bg-secondary text-secondary-foreground"
                  : "text-muted-foreground hover:text-foreground",
              )}
            >
              {label}
            </button>
          ))}
        </div>

        {tab === "library" && (
          <>
            <div className="space-y-1">
              <Label htmlFor="asset-search" className="sr-only">
                Search assets
              </Label>
              <div className="relative">
                <Search
                  className="text-muted-foreground pointer-events-none absolute top-1/2 left-2 size-3.5 -translate-y-1/2"
                  aria-hidden
                />
                <Input
                  id="asset-search"
                  value={query}
                  onChange={(event) =>
                    applyFilters(category, event.target.value)
                  }
                  placeholder="Search badges, frames, effects"
                  className="h-8 pl-7 text-xs"
                  autoComplete="off"
                />
              </div>
            </div>

            {categories.length > 0 && (
              <div
                className="flex flex-wrap gap-1"
                aria-label="Filter by category"
              >
                <button
                  type="button"
                  aria-pressed={category === null}
                  onClick={() => applyFilters(null, query)}
                  className={chipClass(category === null)}
                >
                  All
                </button>
                {categories.map((entry) => (
                  <button
                    key={entry.key}
                    type="button"
                    aria-pressed={category === entry.key}
                    onClick={() => applyFilters(entry.key, query)}
                    className={chipClass(category === entry.key)}
                  >
                    {CATEGORY_LABEL[entry.key] ?? entry.key}{" "}
                    <span className="text-muted-foreground">{entry.count}</span>
                  </button>
                ))}
              </div>
            )}

            {libraryLoading && (
              <p
                className="text-muted-foreground flex items-center gap-2 text-xs"
                role="status"
              >
                <Loader2
                  className="size-3.5 animate-spin motion-reduce:animate-none"
                  aria-hidden
                />
                Loading the asset library…
              </p>
            )}

            {libraryError && !libraryLoading && (
              <div role="alert" className="space-y-2">
                <p className="text-destructive text-xs">{libraryError}</p>
                <Button size="sm" variant="outline" onClick={onReloadCatalog}>
                  Try again
                </Button>
              </div>
            )}

            {!libraryLoading && !libraryError && catalogEmpty && (
              <p
                className="text-muted-foreground text-xs"
                data-testid="asset-library-empty"
              >
                {soundCount > 0
                  ? `${soundCount} built-in sound ${
                      soundCount === 1 ? "effect is" : "effects are"
                    } in the Audio panel; this build ships no built-in images.`
                  : "No built-in assets are installed in this build. Upload your own image in the “Your images” tab to add an overlay."}
              </p>
            )}

            {!libraryLoading && !libraryError && !catalogEmpty && library && (
              <ul className="grid max-h-64 grid-cols-2 gap-2 overflow-y-auto pr-1">
                {filteredVisual.map((asset) => (
                  <li key={asset.id}>
                    <button
                      type="button"
                      disabled={asset.locked || Boolean(disabledReason)}
                      onClick={() => insertCatalog(asset)}
                      aria-label={
                        asset.locked
                          ? `${asset.title} — needs a separate credit quote before use`
                          : `Insert ${asset.title}`
                      }
                      title={assetMetadata(asset)}
                      className={cn(
                        "group bg-muted/40 w-full space-y-1 rounded-lg border p-1.5 text-left",
                        "focus-visible:ring-ring focus-visible:ring-2 focus-visible:outline-none",
                        asset.locked
                          ? "cursor-not-allowed opacity-70"
                          : "hover:border-foreground/30",
                        disabledReason && "cursor-not-allowed opacity-60",
                      )}
                    >
                      <span className="bg-background relative flex aspect-square w-full items-center justify-center overflow-hidden rounded-md">
                        {(asset.thumbnail_url ?? asset.media_url) ? (
                          // eslint-disable-next-line @next/next/no-img-element -- presigned S3 thumbnail, not a static Next asset
                          <img
                            src={asset.thumbnail_url ?? asset.media_url}
                            alt=""
                            className="size-full object-contain"
                            loading="lazy"
                            draggable={false}
                          />
                        ) : (
                          <Lock
                            className="text-muted-foreground size-4"
                            aria-hidden
                          />
                        )}
                      </span>
                      <span className="block truncate text-[11px] font-medium">
                        {asset.title}
                      </span>
                      <span className="text-muted-foreground flex items-center gap-1 text-[10px]">
                        {asset.locked
                          ? "Quote required"
                          : (CATEGORY_LABEL[asset.category] ?? asset.category)}
                        {asset.label ? ` · ${asset.label}` : ""}
                      </span>
                      {!asset.locked && (
                        <span className="text-muted-foreground block truncate text-[10px]">
                          {asset.media.width && asset.media.height
                            ? `${asset.media.width}×${asset.media.height} · `
                            : ""}
                          {licenseLabel(asset.license.kind)}
                        </span>
                      )}
                    </button>
                  </li>
                ))}
              </ul>
            )}

            {!libraryLoading &&
              !libraryError &&
              !catalogEmpty &&
              filteredVisual.length === 0 && (
                <p
                  className="text-muted-foreground text-xs"
                  data-testid="asset-library-no-matches"
                >
                  No built-in assets match this search. Clear it, or upload your
                  own image in the “Your images” tab.
                </p>
              )}

            {!premium && (library?.assets.length ?? 0) > 0 && (
              <p className="text-muted-foreground text-[11px]">
                Premium assets are visible but locked; nothing is fetched for
                them until they are unlocked.
              </p>
            )}

            {!libraryLoading && soundCount > 0 && visualAssets.length > 0 && (
              <p
                className="text-muted-foreground text-[11px]"
                data-testid="asset-library-sounds-hint"
              >
                {soundCount} sound {soundCount === 1 ? "effect" : "effects"}{" "}
                from the catalog are added from the Audio panel so they land on
                the audio track.
              </p>
            )}
          </>
        )}

        {tab === "uploads" && (
          <div className="space-y-2">
            <input
              ref={inputRef}
              type="file"
              accept="image/png,image/jpeg,image/webp"
              className="sr-only"
              id="overlay-image-upload"
              onChange={(event) => void handleFile(event.target.files?.[0])}
            />
            <Button
              size="sm"
              variant="outline"
              className="w-full"
              disabled={busy}
              onClick={() => inputRef.current?.click()}
            >
              {busy ? (
                <Loader2
                  className="size-3.5 animate-spin motion-reduce:animate-none"
                  aria-hidden
                />
              ) : (
                <Upload className="size-3.5" aria-hidden />
              )}
              {busy ? "Uploading…" : "Upload an image"}
            </Button>
            {putInFlight && uploadProgress && (
              <div role="status" aria-live="polite" className="space-y-1">
                <div className="text-muted-foreground flex justify-between text-xs">
                  <span>
                    {uploadStage === "validating"
                      ? "Checking file…"
                      : "Uploading image"}
                  </span>
                  <span>{uploadProgress.percent}%</span>
                </div>
                <progress
                  aria-label="Image upload progress"
                  max={100}
                  value={uploadProgress.percent}
                  className="accent-primary h-1.5 w-full overflow-hidden rounded-full"
                />
              </div>
            )}
            {uploadError && (
              <p className="text-destructive text-xs" role="alert">
                {uploadError}
              </p>
            )}

            {imagesLoading && (
              <p className="text-muted-foreground text-xs" role="status">
                Loading your images…
              </p>
            )}
            {imagesError && !imagesLoading && (
              <div role="alert" className="space-y-2">
                <p className="text-destructive text-xs">{imagesError}</p>
                <Button size="sm" variant="outline" onClick={onReloadImages}>
                  Try again
                </Button>
              </div>
            )}
            {!imagesLoading && !imagesError && images.length === 0 && (
              <p className="text-muted-foreground text-xs">
                No overlay images yet. PNG, JPG, or WebP up to 8 MB.
              </p>
            )}

            {images.length > 0 && (
              <ul className="grid max-h-64 grid-cols-2 gap-2 overflow-y-auto pr-1">
                {images.map((asset) => (
                  <li key={asset.id}>
                    <button
                      type="button"
                      disabled={Boolean(disabledReason)}
                      onClick={() =>
                        onInsert({
                          assetId: asset.id,
                          title: asset.file_name,
                          position: "bottom_right",
                          size: "md",
                          opacity: 1,
                        })
                      }
                      aria-label={`Insert ${asset.file_name} as an overlay`}
                      className={cn(
                        "bg-muted/40 hover:border-foreground/30 w-full space-y-1 rounded-lg border p-1.5 text-left",
                        "focus-visible:ring-ring focus-visible:ring-2 focus-visible:outline-none",
                        disabledReason && "cursor-not-allowed opacity-60",
                      )}
                    >
                      <span className="bg-background flex aspect-square w-full items-center justify-center overflow-hidden rounded-md">
                        {/* eslint-disable-next-line @next/next/no-img-element -- presigned S3 object */}
                        <img
                          src={asset.preview_url}
                          alt=""
                          className="size-full object-contain"
                          loading="lazy"
                          draggable={false}
                        />
                      </span>
                      <span className="block truncate text-[11px] font-medium">
                        {asset.file_name}
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}

        {disabledReason && (
          <p className="text-muted-foreground text-[11px]">{disabledReason}</p>
        )}
        <p className="text-muted-foreground text-[11px]">
          Overlays run from the playhead for 5 s by default and are trimmed in
          the inspector. Timeline length:{" "}
          {Math.max(0, durationSeconds).toFixed(1)} s.
        </p>
      </div>
    </section>
  );
}

function chipClass(active: boolean) {
  return cn(
    "rounded-full border px-2 py-0.5 text-[11px] transition-colors",
    "focus-visible:ring-ring focus-visible:ring-2 focus-visible:outline-none",
    active
      ? "bg-secondary text-secondary-foreground border-transparent"
      : "text-muted-foreground hover:text-foreground",
  );
}

/** Per-asset provenance shown on hover; the API already returns it. */
function assetMetadata(asset: LibraryAsset): string {
  return [
    asset.title,
    asset.tags.length > 0 ? `tags: ${asset.tags.join(", ")}` : null,
    asset.media.width && asset.media.height
      ? `${asset.media.width}×${asset.media.height}`
      : null,
    licenseLabel(asset.license.kind),
    asset.license.attribution,
  ]
    .filter(Boolean)
    .join(" · ");
}

function licenseLabel(kind: string): string {
  if (kind === "original") return "Original";
  if (kind === "cc0") return "CC0";
  if (kind === "cc_by") return "CC BY";
  return kind;
}
