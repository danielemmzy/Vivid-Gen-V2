# Built-in assets library

`manifest.json` is the single source of truth for curated, renderable assets.
There is no database catalog. The app reads the manifest; media lives in the S3
`library/` prefix at immutable content-addressed keys
(`library/{asset_id}/{sha256[:12]}.{format}`).

## What ships

Version `2026.11.1` is the 38-asset starter pack:

| Category | Count | Render kind |
| --- | --- | --- |
| `images_backgrounds` | 6 | full frame |
| `icons_stickers` | 6 | raster overlay |
| `badges_cta` | 5 | raster overlay |
| `frames_borders` | 4 | full frame |
| `titles_lower_thirds` | 4 | full frame, `text_plate` |
| `three_d` | 3 | raster overlay |
| `overlays_effects` | 5 | full frame |
| `music_sfx` | 5 | audio |

33 WebP rasters (512², 960×540, or 1920×1080) and 5 WAV effects, 1.88 MB total.
12 entries are `featured_in_editor` so the panel opens on a usable quick-start
set. Every entry is `tier: "free"`, `license.kind: "original"`,
`commercial_use: true`, attribution `Vivid Gen`.

There are **no stock files** in the pack. Licensed stock is a separate,
reviewable change: see `STOCK_CANDIDATES.md` for the sources checked, the terms
retrieved, and the per-asset gate a stock file must pass before it may be
committed. `PROVENANCE.md` records how the original media is produced and what
was verified.

## Policy

- **Original only.** Every shipped asset must be authored for Vivid Gen or
  carry recorded, compatible terms. No CapCut assets, no scraped thumbnails, no
  stock files without a licence record.
- **Commercial use is mandatory.** `license.commercial_use` must be `true`.
- **`cc_by` requires attribution.** The attribution string is returned by
  `GET /assets/library` and shown in the asset preview UI.
- **Music beds are deferred.** The pack ships original procedural SFX (whoosh,
  click, riser, pop, swipe). A music bed is added only after commercial-use
  licensing and attribution requirements are verified and documented here.
- **3D is a pre-rendered image.** The manifest renders 3D-style assets as
  transparent rasters and the UI labels them `3D-style · pre-rendered image`.
  No GLB/glTF, no interactive rotation, no real-time 3D claim.
- **No animated assets** unless the renderer reproduces them frame-accurately.
  The manifest has no video format at all, so video clips cannot be added
  without a contract change.
- **Neutral plates.** V1 ships neutral palettes; brand recolouring is deferred.
- **Deprecated assets still render.** Objects are never deleted from `library/`;
  deprecated entries are hidden from new saves but resolved for existing
  timelines.

## Entry shape

```json
{
  "id": "lib_badge_new_01",
  "category": "badges_cta",
  "title": "New badge",
  "tags": ["badge", "new", "pill"],
  "tier": "free",
  "render_kind": "raster_overlay",
  "capabilities": ["raster_overlay"],
  "media": {
    "path": "raster/lib_badge_new_01.webp",
    "format": "webp",
    "width": 512,
    "height": 512,
    "sha256": "<64 lowercase hex chars>"
  },
  "license": {
    "kind": "original",
    "commercial_use": true,
    "attribution": "Vivid Gen",
    "url": null
  },
  "defaults": { "position": "bottom_right", "size": "md", "opacity": 1.0 },
  "text_slot": null,
  "featured_in_editor": true,
  "deprecated": false
}
```

`text_plate` entries must carry a `text_slot`; inserting one creates a plate
layer plus a paired text layer so no text is baked into the raster.

## Generating and validating

```powershell
cd backend

# Rebuild all 38 files and rewrite manifest.json (deterministic; slow on a busy host)
..\.venv\Scripts\python.exe scripts\generate_library_originals.py --force

# Files on disk still match the recorded sha256 / dimensions / durations
..\.venv\Scripts\python.exe scripts\generate_library_originals.py --check

# Validate the pack; the default mode touches no storage at all
..\.venv\Scripts\python.exe -m app.scripts.sync_asset_library

# Read-only: are the keys already in the bucket?
..\.venv\Scripts\python.exe -m app.scripts.sync_asset_library --check

# Publish missing keys (never deletes, never overwrites a different hash)
..\.venv\Scripts\python.exe -m app.scripts.sync_asset_library --upload
```

`--json` prints the machine-readable report; `--stage DIR` points at a staged
copy of the pack. Validation is standard-library only (no Pillow import), so it
runs wherever the backend runs; MP3 would additionally need `ffprobe`, which is
why the pack ships WAV.

The sync gate rejects: unknown or duplicate ids, duplicate media paths,
directory traversal, files over the 16 MB library cap, sha256 drift, magic bytes
that contradict the declared format, image-header dimensions or WAV durations
that disagree with the manifest, and any entry whose licence is not cleared for
commercial use (or that omits the attribution/URL its licence kind requires).

## Validation

```powershell
python -m pytest tests/test_asset_library.py tests/test_sync_asset_library.py tests/test_assets_library_api.py
```

That suite (69 tests) covers the schema, the sync gate, the publish/idempotency
contract, and the catalog endpoint. The schema rejects unknown categories,
capabilities, formats, duplicate ids or media paths, non-commercial licences,
missing attribution for `cc_by`, raster entries without dimensions, audio
entries without duration, and any 3D entry that is not a raster. The sync gate
additionally rejects missing/oversized files, sha256 and header drift, renamed
extensions, and any entry that is not cleared for commercial use.
