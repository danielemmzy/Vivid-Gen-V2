# Provenance of the built-in starter pack

Every media file in `raster/` and `audio/` is original work authored for Vivid
Gen. There are **no stock files** in this pack, no scraped thumbnails, and no
third-party fonts: each entry's `license.kind` is `original`, `commercial_use`
is `true`, and the attribution is `Vivid Gen`.

## How the files are made

`backend/scripts/generate_library_originals.py` is the only source of media. It
is deterministic: every random draw uses a per-asset `random.Random(seed)` and
`Image.effect_noise` is seeded by Pillow's fixed generator, so re-running it
reproduces the same bytes — which is why `manifest.json` can carry real sha256
hashes and the sync step can treat a hash mismatch as corruption.

| Layer | Tool | Notes |
| --- | --- | --- |
| Rasters (33 WebP) | Pillow 12.3.0, WebP encoder, `method=6`, `quality=88` | Generated at 1–2× and downscaled with LANCZOS; no FreeType text is drawn, so nothing depends on installed fonts. |
| SFX (5 WAV) | Python standard library `wave` + hand-written synthesis | PCM 16-bit mono, 44.1 kHz. No codec dependency, and the duration is measurable with `wave` alone. |

Reproduce or audit:

```bash
cd backend
python scripts/generate_library_originals.py --force          # regenerate media + manifest
python scripts/generate_library_originals.py --check          # files still match the hashes
python -m app.scripts.sync_asset_library                      # validate the pack (dry run)
```

The generator's flags are `--force`, `--manifest`, and `--check`.

## What each asset is, and why it exists

| Category | Count | Construction |
| --- | --- | --- |
| `images_backgrounds` | 6 | Multi-stop gradients, radial colour blobs, low-frequency mottle, and seeded grain. 1920×1080 opaque. |
| `icons_stickers` | 6 | Single-weight glyphs drawn at 2× with round caps, downscaled. White with alpha so a brand colour can sit behind them. No baked text. |
| `badges_cta` | 5 | Pill/tag/star plates with abstract "copy" bars instead of words, so they stay language-neutral. |
| `frames_borders` | 4 | Full-frame borders and mattes with a transparent window. |
| `titles_lower_thirds` | 4 | Blank title bands only: the copy comes from a paired text layer (`text_plate` + `text_slot`), never from the raster. |
| `three_d` | 3 | Pre-rendered "3D-style" rasters (coin, chrome arrow, isometric cube). Explicitly images, not GLB/glTF. |
| `overlays_effects` | 5 | Grain, light leak, vignette, dust, gradient wash, all with alpha for compositing. |
| `music_sfx` | 5 | Procedural one-shots: whoosh, click, riser, pop, swipe. |

Two construction rules are load-bearing:

1. **No text is baked into any raster.** A baked "SALE" or "NEW" would only
   work in one language and would fight the editor's typography, so badges use
   abstract bars and titles use the paired-text contract.
2. **Alpha is composited, never overdrawn.** `ImageDraw` replaces the alpha
   channel instead of blending, so every translucent element is a separate RGBA
   layer composited with `Image.alpha_composite` (or `ImageChops.multiply`
   against a silhouette). Drawing a 90/255 highlight directly produced a
   see-through hole in the first draft of the coin and a semi-transparent seam
   through the chrome arrow.

## Verification performed

- `python scripts/generate_library_originals.py --check` → "38 assets match the manifest".
- `python -m app.scripts.sync_asset_library` → `38 entries, 38 valid, 0 invalid`, no storage touched.
- Forced regeneration reproduces every file byte-identically except the one
  intentionally resized asset the resize changed (`lib_effect_grain_01`, rendered
  at 960×540 to keep it ~640 KB instead of ~2.5 MB).
- Header-level checks confirm the declared dimensions (`sync_asset_library`
  parses VP8/VP8L/VP8X and PNG headers without Pillow) and the declared WAV
  durations (stdlib `wave`).
- Visual review via a rendered contact sheet at the time of writing.

## Not in this pack, and why

- **Video clips.** The manifest schema (`Media.format`) and the renderer accept
  only `webp`/`png` and `mp3`/`wav`; there is no video asset type, no
  `render_kind` for it, and `docs/EDITOR_AND_ASSET_LIBRARY_PLAN.md` explicitly
  defers them. Shipping a "video" file that no code path can accept would be a
  lie dressed as progress, so the request for clips is recorded as a contract
  decision to make, not silently dropped.
- **Music beds.** Same document defers curated music to a later licensing
  review; uploaded brand-kit and project audio already work.
- **Stock imagery.** See `STOCK_CANDIDATES.md`: nothing was downloaded, and the
  checklist is what a human must sign off before an entry may leave
  `pending_review`.

## Change control

`manifest.json` is generated, not hand-edited. A hash change must be produced by
re-running the generator; the sync step rejects any file whose bytes and hash
disagree, so an out-of-band edit cannot reach the catalog.
