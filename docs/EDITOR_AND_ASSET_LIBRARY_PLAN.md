# V1 Editor + Built-in Assets Library — implementation plan

Status: **approved; Phases 0–6 implemented and verified locally up to the object-storage boundary (2026-11-15)**.
Phase 7 hardening is partially done. The 38-entry catalog pack now exists and validates locally; publishing it to the
`library/` prefix remains blocked by S3 write permission, and no hosted provider/S3 render has been verified.
Base: `C:\Users\SAMSUNG\Documents\Vivid-Gen-V2`, local Docker DB `core.alembic_version = 0019_asset_image_key_unique`.

This plan implements the eight approved editor decisions plus the Assets Library brief. It is grounded in the
current code, not in assumptions: every "today" statement below cites the file and behaviour that was inspected.

### Approval record (2026-11-11)

1. Per-shot estimate endpoint is read-only: no reserve, deduct, or ledger mutation.
2. Previews are capped at 120 s / 420p and explicitly labelled; no silent truncation, with queue limits and
   retention cleanup.
3. Library media uses the new immutable `library/` prefix, manifest-driven sync, and hash/dimension/format
   validation.
4. V1 ships original procedural SFX only; music beds wait for verified commercial licensing + attribution.
5. 3D assets are labelled "3D-style · pre-rendered image".
6. Playwright browser tests + a CI job are required; manual release verification remains.
7. Premium uses the existing Creator/Studio `premium_assets` entitlement, enforced server-side at catalog,
   save, and render; no payment integration.
8. One current master, immutable render-job outputs/snapshots, failed renders never replace the last good
   master, and older jobs never overwrite newer successful exports.
9. Neutral plate palettes in v1; brand recolouring deferred.
10. Keep the 500 KB timeline limit with clear server-side errors.

Mandatory additions: race protection for timeline saves, regeneration, previews, and master renders; promotion
only from valid completed renders; previews isolated from project status/master/credits; verified master
reservation/reconciliation; v1 compatibility and synchronous paths preserved; real-image FFmpeg preflight;
safe deployment order with rollback/compatibility docs; auditable licences; no silent drops.

---

## 1. Current architecture (verified) and what it forces

### 1.1 Request/render path today

```
Next.js server action ──► FastAPI /api/v1 ──► PostgreSQL schema core
        │                         │
        │                         ├─ project.metadata_json["editor_timeline"]  (single JSON document)
        │                         ├─ production / production_task / render_job
        │                         └─ ARQ (Redis) ──► worker ──► services/media/renderer.py
        │                                                          │
        └─ presigned S3 URLs ◄── services/storage/s3.py ◄──────────┘  ffmpeg (distro build)
```

- FFmpeg is the only renderer. `services/media/renderer.py::render(RenderManifest)` is the canonical sequence:
  normalize clips → `concat_clips` → audio timeline (`compose_audio_timeline` + `normalize_loudness`) →
  burn captions → image overlays → text overlays → duration validation → upload.
- `jobs/production.py::run_render_task` is the DAG sink. It finalises `project.output_s3_key`,
  `project.status = ready`, creates a `master` Asset, and calls `ProductionBudgetService.reconcile_on_completion`.
- `POST /projects/{id}/render-editor` (`routers/projects.py:478`) re-arms only the existing RENDER task on the
  current production and queues it. It performs **no** credit reservation.

### 1.2 Timeline document today

- Type/contract: `frontend/src/actions/projects.ts:85-119` — `version: 1`, `clips[]`, `textLayers[]`,
  `audioLayers[]`, `aspectRatio`, `zoom`, `selectedId`.
- Save: `PUT /projects/{id}/editor-timeline` (`routers/projects.py:148-252`). Caps 300/500/100, 500 KB,
  per-clip timing/volume/transition validation, shot ownership check, aggregates
  `Shot.timeline_duration_seconds`, rewrites shot order and prompt. **No revision, no ETag, no row lock.**
- Render consumption: `orchestration/render_manifest_builder.py:145-167` maps `clips` to `VideoTrack`
  (order, trim, volume, mute). `textLayers` are mapped at lines 468-481.

### 1.3 Gaps that dictate backend work (not UI work)

| Feature requested | Reality today | Consequence |
| --- | --- | --- |
| Fade transitions | Nothing reads `clip.transition`. `concat_clips` uses the concat **demuxer** with `-c copy` (`ffmpeg.py:239`). No `xfade`/`acrossfade` anywhere. | UI-only transition control would be a lie. Implement xfade/acrossfade + duration maths. |
| `audioLayers` (uploaded music) | Validated on save (`projects.py:222-232`), **never read** by the manifest builder. Only the DAG MUSIC task produces audio tracks. | Uploading music today is cosmetic. Builder + renderer must consume `audioLayers`. |
| Asset/image overlays from the editor | Manifest `overlays` come only from the DAG BRANDING task. `overlay_image` supports 4 corners, fixed natural size, no timing, no opacity per layer. | Add timed, scaled overlay primitives and a timeline `assetLayers` section. |
| Text styling | `add_text_overlay` hardcodes `fontsize=36`, white on 55% black box, 3 positions (`center`, `top_center`, `bottom_center`). `textLayers` style selects position only. | Add size presets + four safe-area positions; text remains a burn-in. |
| Captions | Only exist if the VOICE task transcribed narration. No toggle; the builder always attaches the caption track if the task completed. | Add an explicit `captions.enabled`; show the tab disabled when no caption asset exists. |
| Shot media in the browser | `_shot_dict` returns `generation_id`/`generation_history` but **no playable URL** (`projects.py:94-107`). | Add short-TTL presigned `preview_url` (+ thumbnail) for the selected completed generation. |
| Uploaded editor assets | `studio-editor.tsx` calls `listProjectAssets` / `registerProjectAsset` → `GET/POST /projects/{id}/assets`. **Those routes do not exist in the backend.** | The current upload button cannot work. Implement the endpoint (audio only in v1) or remove the calls. |
| Per-shot credit estimate | `estimate_reservation` exists (`services/generation/pricing.py`), and production-level estimates exist, but there is no per-shot estimate endpoint. | Add `GET /projects/{id}/shots/{shotId}/estimate` for the confirm-before-regenerate dialog. |
| Preview render | `render-editor` writes `generations/{uid}/projects/{pid}/master.mp4` and flips the project to `ready`. | A preview must **not** overwrite the master or change project status → separate preview job + key. |
| Asset catalog | `Asset` requires `project_id` + `user_id` and is per-project. There is no catalog/marketplace concept. | Library metadata lives in a code manifest; media in a new immutable S3 prefix. No DB catalog. |
| Browser tests | No Playwright/component runner; only `node --test` for email. | Add Playwright (dev dependency + CI job) or explicitly scope browser verification out. |
| SVG in the renderer | No `Pillow`, `cairosvg`, or `resvg` in the image. Overlay filter needs a raster. | Ship curated PNG/WebP for rendering; SVG sources are repo-only and never parsed at request time. |

### 1.4 Approved product rules this plan preserves

- Overview is default. Edit unlocks at ≥1 ready clip and lives at `/projects/[id]?view=edit`.
- Same route/shell/tokens; budget + DAG move into a collapsed **Details** disclosure.
- Approximate DOM preview + explicitly labelled **Preview render (420p)**.
- FFmpeg stays authoritative; no Diffusion Studio / OpenCut / Remotion.
- Timeline v2: monotonic revisions, v1 compatibility, 409, rendered snapshot tracking.
- Text ≠ Captions. No fake editable cues.
- Fade only, ≤ 0.5 s, verified duration/overlap maths.
- Uploaded user audio + brand-kit music, volume/fade/mute. No second music-generation pipeline.
- Four safe-area positions + size presets.
- Regeneration reuses existing shot versioning, confirms estimated credits, keeps prior versions, marks the
  export stale.
- 8–12 original overlays in the editor, plus a 30–50 asset library.
- Preview rendering never spends generation credits.

---

## 2. Target architecture

### 2.1 Three separate concerns

1. **Generated media** — owned by the production DAG (`shot.generation_id`, generation history, voice,
   captions, music, branding assets). Nothing in the editor creates media.
2. **Editing instructions** — one versioned `EditorTimeline` document in `project.metadata_json`, with
   server-assigned revisions and server-validated references (shot IDs, owned asset IDs, catalog asset IDs).
3. **Rendered artefacts** — `RenderJob` rows with purpose `master | preview`, the revision and shot-version
   snapshot they rendered, and an immutable output key. FFmpeg is the only producer.

### 2.2 Data flow

```
GET /projects/{id}
  ├─ shots[].preview_url / thumbnail_url / preview_expires_at   (presigned, selected completed version)
  ├─ editor_timeline (v1 or v2) + revision
  ├─ latest_render { purpose, revision, shot_versions, status, url, completed_at }
  └─ captions_available, edit_unlocked, asset_catalog_version

PUT /projects/{id}/editor-timeline  { base_revision, timeline }
  ├─ 200 { revision, timeline }                     (server assigns revision+1)
  └─ 409 { current_revision, current_timeline }     (no write)

POST /projects/{id}/render-editor { purpose: "master" }
  └─ 202 { render_job_id }                          (re-arms RENDER; snapshot captured at render start)

POST /projects/{id}/preview-render
  └─ 202 { render_job_id }                          (dedicated ARQ job, 420p, previews/ prefix, no credits)

GET /projects/{id}/render-jobs/{job_id}
  └─ { status, step, progress, output_url, timeline_revision, shot_versions, error }
```

### 2.3 Preview vs master (must not be confused)

| | Preview render | Master export |
| --- | --- | --- |
| Trigger | "Preview render (420p)" | "Render video" |
| Job | `run_preview_render` (new, direct ARQ) | existing RENDER task via scheduler |
| Output key | `previews/{uid}/projects/{pid}/preview_r{rev}_{job}.mp4` | `generations/{uid}/projects/{pid}/renders/{job}/master.mp4` (immutable per job) |
| Project pointer | never touched | atomically promoted only after a valid completed render |
| Resolution | forced 420p short edge | project resolution |
| Project status | **unchanged** | `assembling → ready` |
| Master asset/URL | untouched; preview URL returned separately | new master asset + project pointer |
| Credits | zero; no budget reconciliation | zero generation credits; existing budget reconciliation only |
| Retention | keep last 3 per project + 7 days | immutable outputs retained; only the pointer changes |
| Label | "Preview · 420p · approximate" | "Final export" |

Preview is capped at `preview_render_max_seconds = 120` and the UI/job response says
"Preview covers the first 2:00" when truncated. Truncation is explicit in the RenderJob response; a preview
never silently renders less than the timeline. Concurrency is bounded (one preview per project; a global ARQ
queue limit) and retention cleanup deletes preview objects older than 7 days or beyond the last 3 per project,
with an ownership check.

Master outputs are **never overwritten**. Each render job writes a new immutable key and the project's
`output_s3_key` pointer is promoted atomically only when `status=completed`, `purpose=master`, an output key
exists, and the job is newer than the current master job. A failed/cancelled render or a preview can never
promote. Existing `master.mp4` keys keep working for v1 projects; the first new master render writes a new key
without deleting the old object.

---

## 3. Exact files

### 3.1 Backend — add

| File | Purpose |
| --- | --- |
| `backend/app/services/editor/__init__.py` | package |
| `backend/app/services/editor/timeline.py` | pure v1→v2 normalisation, validation, revision application; pydantic models with strict fields |
| `backend/app/services/editor/render_state.py` | pure master-promotion guard, staleness, preview isolation/truncation |
| `backend/app/services/editor/snapshot.py` | build `{timeline_revision, shot_versions, catalog_version, captions_available}` from DB |
| `backend/app/services/editor/preview.py` | single-flight check, RenderJob creation, key allocation, retention |
| `backend/app/jobs/preview.py` | `run_preview_render(ctx, render_job_id)` |
| `backend/app/services/asset_library/__init__.py` | package |
| `backend/app/services/asset_library/catalog.py` | manifest load, lookup, category/tier filtering, entitlement, S3 key resolution, brand-kit dynamic entries |
| `backend/app/services/asset_library/schema.py` | manifest schema validation (used by tests and the sync script) |
| `backend/app/routers/assets.py` | `GET /assets/library` (catalog + gated presigned thumbnails) |
| `backend/app/scripts/sync_asset_library.py` | validate manifest, verify raster hashes/dimensions, upload immutable media to `library/` |
| `backend/app/services/media/fade_schedule.py` | pure xfade/acrossfade offsets and duration maths |
| `backend/app/services/media/preflight.py` | real-image filter/encoder/font check with actionable remedies |
| `backend/app/scripts/check_media_capabilities.py` | CI/deploy fail-fast entry point for the preflight |
| `backend/app/assets/library/manifest.json` | the catalog (single source of truth) |
| `backend/app/assets/library/sources/*.svg` | original, sanitized SVG sources (never parsed at runtime) |
| `backend/app/assets/library/raster/*.webp`/`*.png` | committed transparent rasters actually rendered |
| `backend/app/assets/library/audio/*.mp3` | original/properly licensed SFX (and music only if cleared) |
| `backend/alembic/versions/0017_render_snapshots.py` | `render_job` snapshot columns + index |
| `backend/tests/test_editor_timeline.py` | validation, v1 compat, revision/409 |
| `backend/tests/test_asset_library.py` | manifest integrity, SVG sanitizer, gating |
| `backend/tests/test_render_snapshots.py` | snapshot/staleness/preview single-flight/credit-free |
| `backend/tests/test_render_state.py` | pure promotion/staleness/preview rules (Phase 0) |
| `backend/tests/test_media_preflight.py` | parser + real-image capability check (marked `ffmpeg`) |
| `backend/tests/test_fade_schedule.py` | pure fade/shorten maths |
| `backend/tests/test_ffmpeg_editor_render.py` | real ffmpeg, marked `ffmpeg` |
| `backend/tests/integration/test_editor_flow.py` | DB+HTTP round trip |
| `backend/tests/media_fixtures.py` | generate testsrc clips/SFX for ffmpeg tests |

### 3.2 Backend — change

| File | Change |
| --- | --- |
| `backend/app/models/render_job.py` | `render_purpose`, `timeline_revision`, `shot_versions_json`, `output_s3_key`, `duration_seconds`, `catalog_version` |
| `backend/app/models/project.py` | `rendered_render_job_id`, `rendered_revision` (nullable pointer metadata) |
| `backend/app/routers/projects.py` | v2 save with `FOR UPDATE` + revision/409; `preview_url`/`thumbnail_url` in `_shot_dict`; versions endpoint; shot estimate; project audio assets (`GET/POST /{id}/assets`, audio only); `preview-render` + `render-jobs/{id}`; extended `render-editor`; `rendered_revision` in `_project_dict` |
| `backend/app/orchestration/render_manifest.py` | `VideoTrack.transition`/`transition_duration_seconds`; `ImageOverlay` timing/scale/margin; `TextOverlay` size/colour; `RenderManifest.render_purpose`/`timeline_revision` |
| `backend/app/orchestration/render_manifest_builder.py` | consume v1/v2 (fade, audioLayers, captions toggle, assetLayers, strict readiness); resolve library + brand-kit asset IDs server-side; preview resolution/key; layer ordering |
| `backend/app/services/media/ffmpeg.py` | `concat_clips_with_fades` (xfade/acrossfade), `overlay_image` scaled+timed, `add_text_overlay` size + corner positions, fade maths helper |
| `backend/app/services/media/renderer.py` | new canonical order: concat+fades → audio → full-frame layers → captions → raster overlays → text; preview duration cap; explicit missing-asset error |
| `backend/app/jobs/production.py` | capture/persist snapshot in `RenderJob`; write immutable output key; promote master only via `render_state.can_promote_master`; failed render leaves the last good master |
| `backend/app/jobs/queue.py` | `enqueue_preview_render(render_job_id)` with `_job_id=f"preview:{id}"` |
| `backend/app/workers/worker.py` | register `run_preview_render` |
| `backend/app/core/config.py` | `s3_library_prefix="library"`, `s3_preview_prefix="previews"`, `preview_render_max_seconds`, `preview_retention_count`, `asset_catalog_entitlement_feature` |
| `backend/app/services/entitlements.py` | add `premium_assets` to Creator/Studio feature lists |
| `backend/app/services/storage/s3.py` | preview/library prefixes, content-type aware upload, owned-key helper; keep delete guard excluding `library/` |
| `backend/app/routers/media.py` | allow `previews/{user_id}/` in `/media/presign-download` ownership check |
| `backend/app/main.py` | mount `assets.router` |
| `backend/requirements.txt` | no new runtime dependency required (no rasterizer at runtime) |

### 3.3 Frontend — add

| File | Purpose |
| --- | --- |
| `frontend/src/components/projects/editor/editor-workspace.tsx` | client shell: state, autosave, revision, render, mode |
| `frontend/src/components/projects/editor/timeline-panel.tsx` | clip strip: reorder, trim, split, locked placeholders, playhead |
| `frontend/src/components/projects/editor/preview-canvas.tsx` | DOM/video preview, overlays, safe-area guides, "approximate" label |
| `frontend/src/components/projects/editor/inspector.tsx` | clip / text / audio / asset properties, regeneration, versions |
| `frontend/src/components/projects/editor/asset-library.tsx` | search, category chips, grid, preview, premium locks, insert |
| `frontend/src/components/projects/editor/audio-panel.tsx` | brand-kit track, upload, volume/fade/mute |
| `frontend/src/components/projects/editor/render-panel.tsx` | preview render, export, progress, staleness, download |
| `frontend/src/components/projects/editor/types.ts` | `EditorTimeline` v2 types |
| `frontend/src/components/projects/editor/timeline-model.ts` | pure reducer/normalise/duration/fade maths |
| `frontend/src/components/projects/editor/timeline-model.test.ts` | `node --test` (same pattern as email tests) |
| `frontend/src/actions/assets.ts` | catalog, project audio assets, layer helpers |
| `frontend/playwright.config.ts`, `frontend/e2e/*.spec.ts` | browser tests |
| `.github/workflows/frontend-quality.yml` | typecheck/unit job + Playwright smoke job |

### 3.4 Frontend — change / remove

| File | Change |
| --- | --- |
| `frontend/src/app/(main)/projects/[id]/page.tsx` | accept `searchParams`; pass `view`; keep wide shell for edit |
| `frontend/src/components/projects/project-detail.tsx` | Overview \| Edit tabs, unlock rule, Details disclosure (budget + DAG), remove unconditional StudioEditor mount |
| `frontend/src/actions/projects.ts` | v2 type, `saveEditorTimeline(baseRevision)`, render/preview/versions/estimate/audio actions, `preview_url` on `Shot`, `latest_render` on `Project` |
| `frontend/src/components/projects/studio-editor.tsx` | **delete** (1802 lines, replaced); no user work preserved there beyond the timeline contract |
| `frontend/package.json` | `@playwright/test` dev dep; `test:unit`, `test:e2e` scripts |

### 3.5 Docs

- This file.
- `docs/PRODUCTION_ROADMAP.md` — one dated entry **after** implementation + verification evidence, plus the
  migration-state line (`0017`). Not before.

---

## 4. Contracts

### 4.1 `EditorTimeline` v2 (additive; v1 still loads)

```ts
type OverlayPosition = "top_left" | "top_right" | "bottom_left" | "bottom_right";
type TextPosition = OverlayPosition | "center" | "top_center" | "bottom_center"; // legacy trio kept
type SizePreset = "sm" | "md" | "lg";
type TransitionKind = "none" | "fade";

interface EditorTimelineV2 {
  version: 2;
  revision: number;                 // server-assigned, monotonic, >= 1
  catalogVersion?: string;          // library manifest used when layers were added
  clips: Array<{
    id: string; shotId: string; title: string; prompt: string;
    duration: number;               // full source duration
    trimStart: number; trimEnd: number;
    transition: TransitionKind;     // "dissolve"|"wipe" from v1 are normalised to "none"
    transitionDuration?: number;    // 0..0.5, default 0.3
    volume: number;                 // 0..100 (unchanged convention)
    muted: boolean;
    generationId?: string;          // version this clip was authored against (informational)
  }>;
  textLayers: Array<{
    id: string; text: string; start: number; duration: number;
    style: "title" | "caption" | "label";  // kept for v1 compatibility
    position?: TextPosition;               // default derived from style
    size?: SizePreset;                     // default "md"
  }>;
  audioLayers: Array<{
    id: string; name: string; assetId: string | null;   // project Asset id, or brandkit:/library: id
    source: "upload" | "brand_kit" | "library";
    start: number; duration: number; volume: number;    // 0..100
    kind: "music" | "voice" | "sfx";
    loop?: boolean; fadeIn?: number; fadeOut?: number; muted?: boolean;
  }>;
  assetLayers: Array<{
    id: string; assetId: string;                        // catalog id or brandkit:{kit}:{slot}
    catalogVersion?: string;
    start: number; duration: number;
    position: OverlayPosition; size: SizePreset;
    opacity: number;                                    // 0..1
    text?: string | null;                               // only for text_plate assets
  }>;
  captions: { enabled: boolean };
  aspectRatio: "16:9" | "9:16" | "1:1" | "4:5";
  zoom: number;
  selectedId: string | null;
}
```

Normalisation rules (server, `services/editor/timeline.py`):

- `version === 1` → `version: 2`, `revision: stored.revision ?? 0`, `assetLayers: []`,
  `captions.enabled: true`, clip `transition` in `{dissolve,wipe}` → `none`, text `position/size` derived from
  `style`. A v1 document is never written back as v1.
- Bounds: 300 clips, 500 text layers, 100 audio layers, **200 asset layers**, 500 KB serialised.
- Referential checks: every `shotId` belongs to the project; every `assetId` is a catalog entry (not deprecated)
  or a `brandkit:{kitId}:{logo|watermark|music}` owned by the caller; every uploaded audio `assetId` is a
  project `Asset` of `type=audio` owned by the caller; no raw S3 keys are accepted anywhere.
- Timing: `0 ≤ start`, `0 < duration`, `start + duration ≤ 3600`; clip `trimStart+trimEnd < duration`;
  fade `0 ≤ d ≤ 0.5` and `d ≤ 0.45 × min(neighbour durations)`.
- Enum/type strictness via pydantic; unknown keys ignored (forward compatibility), invalid values → 422 with
  the offending path.

### 4.2 Endpoints

| Method | Path | Request | Response / errors |
| --- | --- | --- | --- |
| GET | `/projects/{id}` | — | adds `latest_render`, `edit_unlocked`, `captions_available`, `asset_catalog_version`; `shots[].preview_url`, `thumbnail_url`, `preview_expires_at`, `preview_generation_id` |
| GET | `/projects/{id}/shots/{shotId}/versions` | — | `{ versions: [{generation_id, status, duration_seconds, created_at, preview_url, thumbnail_url}], selected }` (max 20, presigned 900 s) |
| GET | `/projects/{id}/shots/{shotId}/estimate` | — | `{ credits, credits_balance, estimated_provider_cost_usd, model_id, duration_seconds, basis }`; 409 if shot not terminal |
| POST | `/projects/{id}/shots/{shotId}/regenerate` | `{prompt?}` (existing) | existing; no contract change |
| PUT | `/projects/{id}/editor-timeline` | `{base_revision, timeline}` | 200 `{revision, timeline, rendered_revision}`; 409 `{current_revision, current_timeline}`; 422/413/403 as today + asset errors |
| POST | `/projects/{id}/render-editor` | `{purpose: "master"}` (default master) | 202 `{queued, render_job_id}`; 409 unfinished tasks/render running/stale asset entitlement; 422 no clips/locked clips |
| POST | `/projects/{id}/preview-render` | — | 202 `{render_job_id}`; 409 preview already running / no clips / locked clips; 403 premium asset |
| GET | `/projects/{id}/render-jobs/{jobId}` | — | `{purpose, status, step, progress, timeline_revision, shot_versions, output_url, duration_seconds, truncated, error}` |
| GET | `/projects/{id}/assets` | — | `{assets: [{id, type, file_name, mime_type, duration_seconds, preview_url}]}` (audio only in v1) |
| POST | `/projects/{id}/assets` | `{key, file_name, mime_type, duration_seconds}` | 201 `{asset}`; validates `uploads/{uid}/` prefix, `audio/*`, `head_object`, `max_upload_bytes` |
| GET | `/assets/library?category=&q=&tier=` | — | `{catalog_version, categories, assets, brand_kit_assets, entitlement}` |

`_shot_dict` addition (only when the selected generation is `completed` **and** `generation.user_id == caller`
**and** `output_s3_key` starts with `generations/{uid}/`):

```python
"preview_url": presign_download(gen.output_s3_key, expires=settings.s3_presigned_ttl_seconds),
"thumbnail_url": presign_download(gen.thumbnail_s3_key) if gen.thumbnail_s3_key else None,
"preview_generation_id": gen.id,
"preview_expires_at": (utcnow + ttl).isoformat(),
```

No URL for queued/processing/failed versions. The editor refreshes URLs via the versions endpoint (and on
`error`/`stalled` playback) because 900 s TTL outlives many editing sessions.

### 4.3 Revision & 409

- `revision` is server-owned. `PUT` compares `base_revision` with the stored value inside a
  `SELECT … FOR UPDATE` on the project row (the current handler has no lock today).
- Missing document → stored revision `0`; first save must send `base_revision: 0`.
- Mismatch → `409` with the stored document and revision, no partial write, no shot mutation.
- On success the server writes `revision = stored + 1` and `updated_at`; it also applies shot order/prompt/
  timeline duration exactly as today.
- Rollback-safe: the document write and shot mutations happen in one transaction.

### 4.4 Render snapshot & immutable master promotion

Migration `0017_render_snapshots` (additive; nullable/defaulted columns only):

```sql
ALTER TABLE core.render_job
  ADD COLUMN render_purpose varchar(16) NOT NULL DEFAULT 'master',
  ADD COLUMN timeline_revision integer,
  ADD COLUMN shot_versions_json json,
  ADD COLUMN output_s3_key varchar(1024),
  ADD COLUMN duration_seconds numeric(10,3),
  ADD COLUMN catalog_version varchar(64);
ALTER TABLE core.project
  ADD COLUMN rendered_render_job_id varchar(128),
  ADD COLUMN rendered_revision integer;
CREATE INDEX ix_render_job_project_purpose_created
  ON core.render_job (project_id, render_purpose, created_at DESC);
```

- `run_render_task` and `run_preview_render` capture, at render start, the timeline revision, the
  `{shotId: generationId}` map actually used, and the catalog version; they persist it **before** assembling
  the manifest and record `output_s3_key`/`duration_seconds` on completion.
- Every render writes an immutable output key
  `generations/{uid}/projects/{pid}/renders/{render_job_id}/master.mp4`. Nothing overwrites an existing key.
- Promotion is a single guarded transaction. It updates `project.output_s3_key`,
  `project.output_duration_seconds`, `project.rendered_render_job_id`, `project.rendered_revision`, status
  `ready`, and creates the master `Asset` **only if** the job is `completed`, `purpose=master`, has a non-empty
  output key, and is newer (`started_at`) than the current `rendered_render_job_id`. The rules are encoded
  in `services/editor/render_state.py` and unit-tested.
- Failed, cancelled, timed-out, preview, and older jobs never promote. A failed render leaves the previous
  master pointer, master asset, and project status intact (only the failed RenderJob records the error).
- Staleness in the UI = `latest master render.timeline_revision !== timeline.revision` **or** the
  `shot_versions` map differs from the current `{shotId: generationId}`. Export is disabled and labelled
  "Edits since last render" / "A scene was regenerated".
- A preview render never clears master staleness; it only updates the preview card and its own RenderJob.
- Known, documented race: the snapshot is taken when the RENDER job starts, not at click time. If the user
  saves mid-render, `rendered_revision` is the revision actually rendered and the UI correctly reports stale.
- Rollback: downgrade drops only the new columns/index. Existing `output_s3_key` values (including legacy
  `master.mp4`) remain valid; the new pointer columns are nullable, so an older backend keeps working.

### 4.5 Storage

```
uploads/{user_id}/{purpose}/{uuid}.{ext}                 existing, user media (music bed)
generations/{user_id}/...                                existing generated media
generations/{uid}/projects/{pid}/renders/{job}/master.mp4  new, immutable master output per render job
library/{asset_id}/{sha256[:12]}.{webp|png|mp3}          new, immutable curated assets
previews/{user_id}/projects/{project_id}/preview_r{rev}_{job}.mp4   new
```

- `library/` is write-only by the deploy script; the app only reads. `delete_object` keeps rejecting it.
- `previews/` is added to `/media/presign-download` ownership checks (`previews/{uid}/` only) and to the
  allowed-delete prefixes with an explicit `previews/{uid}/` ownership check in the cleanup job.
- No public bucket / public-read objects. Thumbnails and previews are presigned or CloudFront-signed via the
  existing `presign_download` path (900 s default, CloudFront when configured).

---

## 5. Security, upload validation, authorization, URL expiry

1. **Authorization** — every new endpoint resolves the project through `_get_owned_or_404` / `get_owned`;
   shots through `get_shot_owned`; audio assets through `project_id + user_id`; generation versions through
   `shot.generation_history ∪ {shot.generation_id}` (never an arbitrary generation ID). Add cross-user tests
   for every route, including a valid key belonging to another user.
2. **Preview URLs** — short TTL (`s3_presigned_ttl_seconds`, 900 s), issued only for completed, user-owned
   generations with the `generations/{uid}/` prefix. No URL for in-flight or failed versions. `preview_expires_at`
   lets the UI refresh instead of showing a broken player.
3. **Uploads** — reuse `POST /uploads/presign` (content-type allowlist, forced extension, 20 req/min). The new
   `POST /projects/{id}/assets` restricts to `audio/*`, requires `uploads/{caller}/` prefix, verifies the object
   exists via `head_object`, enforces `max_upload_bytes`, and probes the duration server-side. `image/svg+xml`
   is **not** in the allowlist; add a regression test so it never becomes one.
4. **SVG** — user SVG is impossible by construction. Curated SVG sources are repo-only, checked by a CI test
   that rejects `<script>`, `on*` attributes, `<foreignObject>`, external `href`/`xlink:href`, CSS `url(http…)`,
   `@import`, and >100 KB. FFmpeg only ever receives committed PNG/WebP.
5. **Premium assets** — enforced on the catalog endpoint (no media URL for locked assets), on the save endpoint
   (422 `ASSET_ENTITLEMENT_REQUIRED`), and again in the manifest builder (403/422 rather than a silent skip).
   Losing entitlement after saving makes the render fail with an actionable message naming the asset; nothing
   is silently dropped. No payment integration is added.
6. **Asset keys** — the client sends catalog IDs, never S3 keys. The builder resolves the key from the manifest
   (`library/{id}/{hash}.{ext}`) or from the caller's owned `BrandKit`/`Asset` row. Unknown, deprecated-removed,
   or wrong-capability IDs fail the request; a missing S3 object fails the render with `ASSET_FILE_MISSING`.
7. **Credits** — preview/preview-render/save/reorder/trim never call `CreditService` or reserve budget. The
   new preview job does not call `reconcile_on_completion`. Regeneration remains the only paid editor action,
   behind an estimate + explicit confirm. A test asserts `credit_transaction` count and balance are unchanged
   across a preview render.
8. **Logging** — log asset IDs, render job IDs and revisions; never presigned URLs, prompts, or user media keys
   at info level.

---

## 6. Renderer work (the part that makes the UI honest)

### 6.1 Fade transitions

- `VideoTrack` gains `transition: "none"|"fade"` and `transition_duration_seconds: float` (0–0.5).
- Pure helper `fade_schedule(durations, fades)` returns `(total_duration, offsets)`:
  `offset_i = Σ_{j<i}(d_j) − Σ_{j≤i}(fade_j)`, `total = Σd − Σfade`, with validation
  `fade_i ≤ 0.5` and `fade_i ≤ 0.45 × min(d_i, d_{i+1})`.
- `concat_clips_with_fades` builds one filter graph:
  `[0:v][1:v]xfade=transition=fade:duration=d:offset=o[v01]; …` and
  `[0:a][1:a]acrossfade=d=d:c1=tri:c2=tri[a01]; …`. Clips are normalised (same size/fps/audio) before this, so
  xfade is valid. Zero fades → existing concat demuxer path (unchanged, fast).
- First clip may have a fade-in and last clip a fade-out (`fade`/`afade`); both capped at 0.5 s.
- `target_duration_seconds` becomes the fade-adjusted total, so the existing ±0.75 s validation now catches
  xfade maths errors instead of hiding them.
- `acrossfade` requires audio on both inputs; `normalize_clip_for_assembly` already forces stereo AAC (silence
  when the source has none), so this is satisfied.

### 6.2 Image/asset overlays

`ImageOverlay` gains `start_seconds`, `duration_seconds`, `scale` (`sm|md|lg|full`), `margin_px`, `z_index`,
and `fit` (`contain|cover`). `overlay_image` computes the pixel box from `manifest.output_width` and applies
`scale=…` + `format=rgba` + `colorchannelmixer=aa=opacity` + `overlay=x:y:enable='between(t,start,end)'`.

Size presets: `sm` 18 % of output width, `md` 28 %, `lg` 42 %, `full` = cover the frame (crop). Four positions:
`top_left`, `top_right`, `bottom_left`, `bottom_right`, 24 px margin.

Layer order (fixed, documented):
1. video concat + fades
2. audio mix + loudness
3. full-frame layers (`z_index < 10`: frames, backgrounds, overlays)
4. captions (so captions are never hidden by a frame)
5. raster overlays (`z_index >= 10`: badges, icons, logos, lower-third plates)
6. text layers

### 6.3 Text

`TextOverlay` gains `size` (`sm=24`, `md=36`, `lg=52` at 720p, scaled by `output_height/720`) and the four
corner positions in addition to the legacy trio. Still a burn-in via `drawtext`; no new styling DSL.
Text layers remain distinct from captions.

### 6.4 Captions

`manifest.caption_track` is attached only when the CAPTIONS task produced an asset **and**
`timeline.captions.enabled !== false` (v1 default true). `GET /projects/{id}` reports
`captions_available: bool`; the UI disables the tab with "Add narration to get captions" when false. No cue
editing, no fabricated cues.

### 6.5 Audio

When `timeline.audioLayers` contains any non-muted `music`/`sfx` layer, the timeline is authoritative: DAG MUSIC
tracks are **not** attached. When it contains none, the DAG MUSIC output is used exactly as today (backward
compatible). Each layer becomes an `AudioTrack` with `role=music|sfx`, resolved `s3_key`, `start`,
`duration` (loop honoured), `volume/100`, `fade_in/out`, and is skipped when muted. `kind="voice"` is read-only
in the UI (narration is DAG-owned).

### 6.6 Strict readiness

For editor-originated renders, a clip whose shot has no completed generation/output is a **blocking error**
(`EditorRenderBlocked`, 422, `blocked_shots: [{shotId, scene_number, status}]`), not a silent drop. The UI
disables render and lists the locked scenes. Legacy (no editor timeline) behaviour is unchanged.

### 6.7 Preview render

`run_preview_render`:

1. load owned project + current production; verify all non-RENDER tasks satisfied; verify no preview job is
   `queued|preparing|rendering` for this project (single-flight);
2. create `RenderJob(render_purpose="preview", timeline_revision=…, shot_versions_json=…, status=preparing)`;
3. build the manifest via the same builder with `purpose="preview"` → short edge 420, output key under
   `previews/{uid}/…`, `target_duration_seconds = min(total, preview_render_max_seconds)` **and**
   `truncated = total > preview_render_max_seconds`;
4. `renderer.render(manifest)`; store `output_s3_key`, `duration_seconds`, `truncated`;
5. update only the RenderJob; project status/output/master are untouched;
6. no asset `master`, no `Exports` row, no budget reconciliation, no credits;
7. retention cleanup keeps the last 3 previews per project plus 7 days and checks `previews/{uid}/` ownership
   before deleting. The `GET /render-jobs/{id}` response and the UI both state when a preview was capped.

### 6.8 Deployment-image preflight

`services/media/preflight.py` checks the real binaries, not a hard-coded assumption:

- required binaries: `ffmpeg`, `ffprobe`;
- required filters: `xfade`, `acrossfade`, `overlay`, `drawtext`, `subtitles`;
- required encoders: `libx264`, native `aac`;
- required fonts: `DejaVu Sans`, `DejaVu Serif` (the deterministic drawtext/subtitle families);
- missing items raise `MediaCapabilityMissing` (503) with `details.missing[]` and a remedy per item.

Run `python -m app.scripts.check_media_capabilities` in CI and before promoting a worker image; it exits
non-zero with an actionable report. Verified in the actual `backend-api` image: FFmpeg
`7.1.5-0+deb13u1`, all five filters, both encoders, and both font families present (see Phase 0 evidence).

---

## 7. Built-in Assets Library

### 7.1 Catalog shape (single manifest, no DB table)

`backend/app/assets/library/manifest.json`:

```json
{
  "version": "2026.11.1",
  "assets": [{
    "id": "lib_frame_minimal_01",
    "category": "frames_borders",
    "title": "Minimal border",
    "tags": ["frame", "minimal", "border"],
    "tier": "free",
    "render_kind": "full_frame",
    "capabilities": ["full_frame_overlay"],
    "media": {"path": "raster/lib_frame_minimal_01.webp", "format": "webp",
              "width": 1280, "height": 720, "sha256": "…"},
    "source_svg": "sources/lib_frame_minimal_01.svg",
    "license": {"kind": "original", "commercial_use": true,
                "attribution": "Vivid Gen", "url": null},
    "defaults": {"position": "bottom_right", "size": "md", "opacity": 1.0},
    "text_slot": null,
    "featured_in_editor": true,
    "deprecated": false
  }]
}
```

`text_plate` assets additionally carry
`"text_slot": {"position": "bottom_left", "size": "md", "max_chars": 48}`; inserting one adds the plate layer
**and** a paired text layer, so no text is baked into the image and no fake "editable graphic" is implied.

`license.kind` ∈ `original | cc0 | cc_by`; `commercial_use` must be `true` for every shipped asset; `cc_by`
requires `attribution` to be rendered in `GET /assets/library` and shown in the preview dialog.

### 7.2 Categories and the initial pack (38 static + dynamic brand-kit entries)

| Category (UI key) | Count | Notes |
| --- | --- | --- |
| Images & backgrounds (`images_backgrounds`) | 6 | full-frame stills: paper, gradient mesh, studio sweep, concrete, neon grid, paper grain |
| Icons & stickers (`icons_stickers`) | 6 | arrow, starburst, underline squiggle, check, play, sparkle |
| Badges & CTA (`badges_cta`) | 5 | new, sale, CTA pill, rating stars, link-in-bio |
| Frames & borders (`frames_borders`) | 4 | minimal, film strip, rounded, polaroid |
| Titles & lower thirds (`titles_lower_thirds`) | 4 | 2 lower-third plates, 1 title card, 1 end card |
| 3D-style (`three_d`) | 3 | pre-rendered transparent rasters: coin, chrome arrow, glossy cube |
| Overlays & effects (`overlays_effects`) | 5 | grain, light leak, vignette, dust, gradient wash |
| Music & SFX (`music_sfx`) | 5 | **original procedural SFX only** in v1: whoosh, click, riser, pop, swipe |
| Brand-kit assets (`brand_kit`) | dynamic | per kit: logo, watermark, music — ownership-resolved, not stored in the manifest |

- 12 of the static assets are marked `featured_in_editor: true` and form the 8–12 quick-start pack required by
  the editor brief: 1 background, 2 icons, 2 badges (new, CTA), 2 frames, 2 lower thirds, title card, end card,
  grain. (As built in `2026.11.1`; the brief caps this at 12.)
- **3D** is labelled "3D-style · pre-rendered image" in the UI and manifest (`render_kind: raster_overlay`).
  No GLB/glTF claim, no interactive rotation.
- **Animated assets are not shipped.** Anything the renderer cannot reproduce frame-accurately is either a
  static raster or absent. A manifest asset may declare only the capabilities the renderer implements; the
  schema rejects unknown capability strings.
- **Music licensing** is explicitly deferred. V1 ships five original procedural SFX and no music beds. Beds
  are added only after a recorded commercial-use licence and attribution review (manifest `license` fields and
  this document updated first). Uploaded brand-kit/user music remains available through the existing upload
  path. No CapCut assets, no scraped thumbnails, no stock files without recorded terms.
- **Auditability:** every manifest entry records `license.kind`, `commercial_use`, `attribution`, and optional
  `url`; the sync script refuses an entry without them, and `GET /assets/library` returns the provenance so the
  UI can show it.

### 7.3 Catalog API and gating

`GET /assets/library` (auth required) returns metadata for every non-deprecated asset plus:

- `thumbnail_url` / `preview_url` only when the caller may use the asset;
- `locked: true, lock_reason: "premium"` and **no media URL** for premium assets without the entitlement;
- `entitlement: {plan_key, premium_assets: bool}`;
- `brand_kit_assets[]` built from the caller's kits (logo/watermark/music), with `applied_automatically` so the
  UI can explain why the logo is already in the video;
- `categories[]` with counts for filters.

Client-side search/filter runs over this payload; the endpoint also accepts `q`/`category`/`tier` for parity.
Media is never bundled into `frontend/public`, so premium gating cannot be bypassed by a direct URL.

### 7.4 Persistence and render fidelity

- Assets are added **only** through `EditorTimeline.assetLayers` / `audioLayers` (no competing document).
- "Add to timeline" and "Add to this scene" create the same layer type (scene insertion just sets
  `start`/`duration` from the selected clip).
- Save validates IDs and entitlement; the manifest builder re-validates and resolves S3 keys server-side;
  the renderer receives ordinary `ImageOverlay`/`AudioTrack` entries. There is one render path.
- Unsupported format/capability → 422 at save and a named error at render; missing object →
  `ASSET_FILE_MISSING`; deprecated-but-referenced assets still render (assets are never physically removed).

### 7.5 Brand-kit interaction

- Logo/watermark continue to be applied by the DAG BRANDING task (current behaviour). The library shows them
  with an "Applied automatically" badge and does not let the user stack a duplicate by default.
- Brand-kit music is insertable as the music bed (replacing the DAG-generated bed through the timeline
  precedence rule in 6.5).
- Recolouring plates with brand colours is **not** in v1 (see deferrals); plates ship in neutral palettes that
  work with any brand.

### 7.6 Deployment of the pack

As built (verified locally with the dry run and the test suite; no storage was
touched):

- `python -m app.scripts.sync_asset_library` (**dry run by default**) validates
  the manifest and every file: schema, path containment, the 16 MB library cap,
  sha256, magic bytes, raster dimensions parsed from the WebP/PNG header, and
  WAV/MP3 duration. It imports no Pillow, so it runs outside the worker image.
- `--check` asks storage whether each content-addressed key exists; `--upload`
  publishes only missing keys; `--json` prints the report; `--stage DIR`
  validates a staged copy. There is no delete path anywhere in the script, so an
  older key survives a changed file.
- The licence gate is re-checked at sync time, not just at schema time: an entry
  without `commercial_use`, without the attribution an `original`/`cc_by` entry
  requires, or without the licence URL a `cc0`/`cc_by` entry requires is
  rejected before anything is published.
- Uploads go to `library/{id}/{sha12}.{ext}`; the rest of the pack's deployment
  contract (worker reads media from `library/` via `download_to_path`, dev
  environment runs the sync once) is unchanged from this plan.
- **Not verified:** a real `--upload` / `--check` against the hosted bucket.
  That needs storage credentials that are out of scope here, and is the one gate
  between "the pack validates" and "the pack is published".

---

## 8. Test strategy

### 8.1 Backend unit (`pytest`, no DB where possible)

| Area | Cases |
| --- | --- |
| Timeline v2 | v1→v2 normalisation; caps; unknown enum; clip timing; fade bounds; cross-project shot; asset ID unknown/premium/deprecated; audio ownership; captions default; 500 KB limit; revision assignment |
| Revision/409 | first save base 0; stale base; concurrent transaction (two sessions, one 409, one 200); no shot mutation on 409; rollback leaves document intact |
| Fade maths | offsets/total for 1–10 clips; zero fades; fade at head/tail; overlap rejection; 0.5 cap; ±0.02 s tolerance |
| Manifest builder | clip order/trim/mute; text position/size; captions on/off and absent; audio precedence (timeline vs DAG); asset layer → overlay fields; strict readiness; preview 420p + capped duration; layer ordering |
| Asset library | manifest schema (unique IDs, categories, formats, licences, hashes, dimensions); premium filtering; brand-kit dynamic entries; unsupported capability rejected; SVG sanitizer (script/on*/foreignObject/external href/CSS url); `image/svg+xml` not uploadable |
| Snapshot/preview | snapshot columns written; staleness comparison; single-flight 409; preview key prefix; project status untouched; **no credit_transaction and unchanged balance** |
| Authorization | every new endpoint cross-user; foreign key in `/assets`; foreign generation in versions; premium save denied server-side |

### 8.2 Integration (Postgres + HTTP)

- create project → plan/approve with fixtures → save timeline v1 → save v2 → 409 from a second client →
  reload returns v2 → `GET /projects/{id}` exposes `latest_render` and `preview_url` → preview job with a
  stubbed renderer → job completed → master URL unchanged → regenerate shot → master staleness true.
- `GET /assets/library` for free vs creator entitlement; premium layer save denied.

### 8.3 Real FFmpeg (marked `ffmpeg`, skipped when the binary is absent)

Generate fixtures with `lavfi` (`testsrc2`, `sine`), then assert with `ffprobe` and raw-frame extraction:

1. two 2 s clips, fade 0.5 → duration ≈ 3.5 s (±0.1), audible audio at the join.
2. fade validation: 0.6 rejected; 0.5 on 0.8 s clips rejected.
3. 512×512 transparent WebP at each of the four corners, each size preset → sampled pixel proves position and
   alpha; no black box.
4. full-frame frame asset → covers the frame and captions remain visible above it.
5. text layer: position corners, size presets, start/end window (frame before start has no text).
6. uploaded MP3: volume 50/mute/fade in/out verified with `volumedetect`; timeline overrides DAG music;
   absent timeline keeps DAG music.
7. missing library object → `ASSET_FILE_MISSING` before any long encode.
8. 420p preview: short edge 420, project master untouched.
9. duration validation still fails loudly on a deliberately wrong target.

### 8.4 Browser (Playwright, new dev dependency)

Every run starts from a committed fixture, not ad hoc SQL:

```powershell
cd frontend
node e2e/seed-editor.mjs          # creates/refreshes the namespaced fixture
$env:E2E_EDITOR_PROJECT_ID = 'proj_e2e_editor_fixture'
$env:E2E_EDITOR_EMAIL      = 'e2e.editor@example.test'
$env:E2E_EDITOR_PASSWORD   = 'e2e-editor-pass-2026'
$env:PLAYWRIGHT_BASE_URL   = 'http://localhost:3001'
$env:PLAYWRIGHT_E2E        = '1'
npx playwright test e2e/editor.spec.ts
node e2e/seed-editor.mjs --clean  # remove the fixture afterwards
```

`seed-editor.mjs` writes one user, project, two shots with completed generations, an approved production plan,
two scene tasks plus a render task, a completed master `render_job`, and a brand kit with `default_music_url`.
Tests stay env-gated, so `npm run test:e2e` never assumes the fixture exists. Re-seed before asserting `rev 0`.
Sign-in is retried briefly because Better Auth rate-limits a burst of sign-ins.

- Overview default; Edit disabled until a clip is ready; `?view=edit` survives reload; back returns Overview.
- Budget/DAG are inside a collapsed Details disclosure in both modes.
- Reorder/trim/split update the duration, autosave, and survive reload.
- 409 banner on two contexts; "Reload latest" fetches the other document.
- Preview render: labelled 420p, progress, result swapped in, "approximate" copy visible.
- After an edit: "Edits since last render" and Export disabled; after regeneration: "A scene was regenerated".
- Library: search, category filter, preview, premium lock (no image request for locked assets), insert,
  reload persistence, request payload contains only catalog IDs.
- Responsive at 390/768/1280 (no horizontal overflow, library usable, inspector reachable).
- Keyboard: tabs, reorder buttons, focus order, labels; reduced-motion respected.

Commands after approval:
`pytest`, `pytest -m ffmpeg backend/tests/test_ffmpeg_editor_render.py`, `ruff check`,
`npm run typecheck`, `npm run test:unit`, `npx playwright test`, `npm run build`.

### 8.5 What is explicitly not tested by automation in v1

- Subjective preview/export visual parity (documented as approximate; the 420p render is the fidelity check).
- CloudFront signed URLs (no CDN provisioned locally; unit-test the branch with a stubbed signer).
- Real provider regeneration charges (no paid calls in tests; the estimate ledger is asserted instead).

---

## 9. Phases, dependencies, acceptance criteria

### Phase 0 — Contracts and guardrails (no UI)

Files: `editor/types.ts`, `timeline-model.ts` + test, `services/editor/timeline.py`, asset manifest schema,
CSV/JSON fixtures, Playwright scaffold, ffmpeg fixture helper.

**Status: implemented and verified locally on 2026-11-11.** Delivered:

- `backend/app/services/editor/timeline.py` — v1→v2 normalisation, bounds, fade-neighbour validation,
  server-owned revision with 409 conflict, camelCase persistence.
- `backend/app/services/editor/render_state.py` — master-promotion guard, staleness, preview isolation and
  truncation.
- `backend/app/services/media/fade_schedule.py` — xfade/acrossfade offsets and the 0.5 s / 45 % limits.
- `backend/app/services/asset_library/{schema,catalog}.py` + `app/assets/library/{manifest.json,README.md}` —
  empty-but-valid manifest, licence/provenance schema, premium/deprecated gating, immutable key resolution.
- `backend/app/services/media/preflight.py` + `app/scripts/check_media_capabilities.py` — real-image
  capability check with remedies.
- New typed exceptions in `core/exceptions.py`; `ffmpeg` pytest marker.
- `frontend/src/components/projects/editor/{types.ts,timeline-model.ts,timeline-model.test.ts}`.
- Playwright scaffold (`playwright.config.ts`, `e2e/smoke.spec.ts`), `test:unit`/`test:e2e` scripts, and
  `.github/workflows/frontend-quality.yml`.

Evidence: backend full suite `171 passed, 16 skipped` (the skips are integration/real-FFmpeg cases unavailable
on this Windows host); `ruff check` clean on every new/changed file (the repo-wide run still has 307
pre-existing findings outside this change); `tsc --noEmit` clean; frontend `13 passed` unit tests; Playwright
smoke `3 passed` against the local `http://localhost:3001`; preflight inside a one-off `backend-api` container
`ok: true` with FFmpeg 7.1.5, `xfade`/`acrossfade`/`overlay`/`drawtext`/`subtitles`, `libx264`/`aac`, and
DejaVu Sans/Serif. No running service was modified and no migration ran. The GitHub Actions workflow has not
been executed on a hosted runner (no repository CI access in this environment), so it is scaffolded, not
claimed as passing.

Accept: unit tests prove v1 compat, bounds, fade maths and manifest schema; `ruff`/`tsc` clean; no behaviour
change in the running app. **Met locally; hosted CI execution remains to be observed.**

### Phase 1 — Persistence, snapshot, read APIs (depends on 0)

Files: migration `0017`, `models/render_job.py`, `routers/projects.py` (save/preview/versions/estimate/assets),
`services/editor/snapshot.py`, `jobs/queue.py` stub, `_shot_dict` previews.

Accept: `PUT` returns revision, stale writes 409 with the current document under a row lock; timestamps/expiry
present; cross-user tests pass; `alembic upgrade head` clean on a backed-up local DB and a fresh DB; v1 projects
still load and render.

Evidence: migration `0017_render_snapshots` applied to the backed-up local `vividgen` database (head
`0017_render_snapshots`; 23 projects, 24 shots and 0 render jobs preserved) and to a throwaway fresh database that
was dropped afterwards; the six `render_job` columns, two `project` columns and
`ix_render_job_project_purpose_created` match the ORM metadata. Backup: `backend/backups/vividgen_20261111_pre_0017.dump`
(156,830 bytes, `pg_restore --list` verified). Backend full suite `206 passed, 16 skipped` (the skips are
real-FFmpeg/Windows cases). `tests/integration/test_editor_phase1.py` covers the row-locked save, the 409 body,
v1 upgrade and repeated-save adoption, cross-user 404s, referential checks, shot versions, the read-only estimate,
audio-asset validation/idempotency, render-job scoping, the Phase-2 preview gate, and editor-render queue guards;
`tests/test_render_snapshots.py` covers URL-issuance and snapshot serialisation. Frontend `tsc --noEmit` clean,
`test:unit` 13 passed, targeted `next lint` clean. Preview rendering remains a gated 503 until Phase 2, and the
running `backend-api-1` container still serves the pre-Phase-1 image, so live HTTP against :8001 is not yet
re-verified. **Met locally; Phase 2 rendering and live-container verification remain.**

### Phase 2 — Renderer capabilities (depends on 1)

Files: `render_manifest.py`, `render_manifest_builder.py`, `ffmpeg.py`, `renderer.py`, `jobs/production.py`,
`jobs/preview.py`, worker registration, config.

Accept: real-ffmpeg tests green for fades, timed/scaled overlays, text, audio, captions toggle, strict
readiness, 420p preview; a preview render completes without touching master/status/credits; a master render
records revision + shot versions.

Evidence: `render_manifest.py`/`render_manifest_builder.py` now emit fade schedules, timed+scaled asset layers,
sized text, editor music/voice/captions, a canonical layer order in `renderer.py`, and `truncated`/420p preview
manifests; `ffmpeg.py` gained `concat_clips_with_fades` (pins `fps`/`setsar` so `xfade` accepts VFR inputs),
timed `overlay_image`, and height-scaled `add_text_overlay`; `jobs/preview.py` renders previews in their own job
(`render_purpose="preview"`) and `jobs/production.py` snapshots revision/`{shotId: generationId}`/catalog version
before assembling, writes an immutable per-job key and promotes only through
`services/editor/render_state.promote_master_update`. A failed render leaves the previous master pointer and
`ready` status intact (`project_status_after_render_failure`; a first render with no master falls back to
`failed`), and `orchestration/scheduler.py` no longer marks the project failed when the only failed task is RENDER.
Migration `0018_asset_audio_key_unique` adds the partial unique index that makes concurrent
`POST /projects/{id}/assets` idempotent; it was applied to the backed-up local `vividgen` database and to a
throwaway database (head `0018_asset_audio_key_unique`, index verified, scratch dropped). Backup:
`backend/backups/vividgen_20261112_pre_0018.dump` (159,038 bytes, SHA256 `14978CDB…F7A65DCD`,
`pg_restore --list` verified).

Verification (local, 2026-11-12): host unit `176 passed, 6 skipped` (skips are real-FFmpeg/Windows cases),
integration `44 passed` against real PostgreSQL (`test_editor_phase2.py` 10 tests: manifest fidelity, 420p/120 s
truncation, promotion+snapshots, superseded/failed renders, preview isolation, real-scheduler status preservation,
first-render failure, preview retention), the deployment image's own suite `181 passed, 1 failed`, the single
failure being
`test_privilege_escalation_http.py::test_correctly_signed_admin_role_is_allowed_through_the_auth_layer`, which
only needs a Postgres connection the one-off container does not have. Real-FFmpeg tests
(`tests/test_media_ffmpeg_real.py`, 5) pass inside `backend-api:latest` (fade duration, overlay visibility window,
text size, audio-track placement, caption cue window). `api`/`worker`/`scheduler` were rebuilt and recreated; a
real-HTTP script against `:8001` passed
19/19 checks: auth/cross-user 404, timeline revision, preview `no_production` 409, preview single-flight 409,
202 with 120 s/420p caps, worker terminal state, snapshot fields, immutable preview/master keys, no project or
credit mutation on failure, and no editor credits spent. Full success-path rendering was **not** exercised
locally because no real S3 media exists (fake keys return 403); hosted provider/S3 render verification and the
Phase 3/4 editor UI remain. **Met locally for backend rendering; hosted render + UI gates open.**

### Phase 3 — Editor shell and routing (depends on 1; can overlap 2 for read-only preview)

Files: project page, `project-detail.tsx`, `editor-workspace.tsx`, `timeline-panel.tsx`, `preview-canvas.tsx`,
`inspector.tsx`, `render-panel.tsx`, actions.

Accept: Overview default, Edit unlock rule, query-param routing, reorder/trim/split, autosave + 409 UX,
playback of the selected version, approximate preview label, Details disclosure; browser tests for these.

**Status: implemented and browser-verified locally on 2026-11-13; hosted verification open.** Delivered:
`editor/editor-workspace.tsx` (shell, autosave/revision, save conflict banner, project + preview polling, render
orchestration), `timeline-panel.tsx` (clip strip, select, reorder, trim, split, remove, playhead/zoom),
`preview-canvas.tsx` (approximate DOM preview, safe-area guides, text overlays, selected-version video),
`inspector.tsx`, `audio-panel.tsx`, `render-panel.tsx`, and `timeline-model.ts` (pure timeline maths plus the
non-async `isRenderJobActive` helper). `project-detail.tsx` now renders Overview | Edit tabs; Overview stays the
default, Edit is disabled until a completed generation exists, and the edit URL is `?view=edit`.
`app/(main)/projects/[id]/page.tsx` accepts `searchParams` and uses the wide shell in edit mode. The legacy
`studio-editor.tsx` is no longer mounted; it was deliberately **not deleted** to preserve pre-existing user work.
Details (budget/DAG) are collapsed inside a native `<details>` disclosure.

Verification (local): `npm run typecheck` clean; `npm run test:unit` **17 passed**; `npm run lint` exit 0 with only
pre-existing `<img>`/hook-dependency warnings; `npm run build` succeeds (`/projects/[id]` 37.9 kB, 174 kB first
load); Playwright `frontend/e2e/editor.spec.ts` **4/4 passed** in 37.1 s against the built Next server on
`:3001`, the real FastAPI API on `:8001`, real PostgreSQL, and the real ARQ worker. The browser run used a real
Better Auth credential sign-in (not a forged cookie) and a seeded completed production, because no paid provider
generation is allowed in this environment. Covered: Overview default and Edit unlock/open; two clips present
without a blank timeline; edit → autosave (revision advances) → reload persistence; preview render terminal status
and complete isolation from master/status/credits; forced master-render failure preserving the previous master and
project status. It also exposed and fixed a real backend defect: `run_render_task`'s exception handler read
`production.project_id` / `render_job.id` after `session.rollback()` had expired those ORM instances, raising
`MissingGreenlet` and leaving the job stuck in `preparing`. Ids are now captured before the try/except; the failure
is recorded on the `RenderJob`/task and the project stays `ready`. `backend/tests/integration/test_editor_phase2.py`
remains **10 passed** after the fix.

Not verified: a successful master render with real S3 media (stored keys return 403 here), hosted CDN/presigned
media, mobile/tablet visual parity, reduced-motion and keyboard-only passes, and the two-browser-context 409
flow. **Local editor shell met; hosted render and the remaining Phase 7 gates open.**

### Phase 4 — Audio, text, captions, regeneration, export (depends on 2 + 3)

Files: `audio-panel.tsx`, inspector sections, `actions/projects.ts`, estimate dialog, versions UI.

Accept: upload music, brand-kit bed, volume/fade/mute persisted and rendered; text positions/sizes rendered;
captions toggle/disable; regenerate shows estimated credits and confirms; prior versions preserved and
selectable; master staleness blocks export until re-render; ledger unchanged by preview.

**Status: implemented for the backend contracts exposed today and browser-verified locally on 2026-11-13;
some inputs remain unavailable.** Delivered and persisted through `PUT /projects/{id}/editor-timeline`: clip
volume/mute, fades/transitions, text wording/style/size/position/timing, captions toggle, uploaded project audio
with start/duration/volume/loop/fades/mute, shot versions (list + select), and a read-only per-shot estimate.
`render-panel.tsx` shows preview progress and real terminal status, master staleness reasons, a preserved-master
failure state, and downloads only when the rendered revision/versions match. Autosave flushes before a render, and
preview rendering is labelled approximate/420p and never updates the master pointer.

Verification: the browser journey above exercised autosave/reload for clip and text edits, preview failure
isolation (real `403` from the absent S3 object, RenderJob `failed`, project/master/credits unchanged), and a
failed master render with the explicit backend reason `The timeline references scenes that are not ready to
render` while the previous master, `rendered_render_job_id`, revision, `ready` status, and credits were unchanged.
DB evidence after the run: one completed seeded master job, one failed preview job, one failed master job; project
`ready`, master pointer/revision `0`, credits `100`.

Not available, and therefore not claimed: a successful real-media export (every object read returns `403` until
the storage principal is fixed) and the built-in catalog pack (the manifest ships empty); paid regeneration (the
estimate/version UI exists but a real provider call was not made). Image overlays now have a real authoring UI
and are browser-tested for insert/edit/reorder/persistence/removal, but their upload path ends at
`STORAGE_ACCESS_DENIED` here, so end-to-end upload and render fidelity are **not** verified.

**Added 2026-11-14 (browser-verified, same suite):**

- Brand-kit music is selectable. `timeline-model.ts` gained `brandKitMusicLayer()`, which stores the audio
  layer as a `brandkit:{kitId}:music` reference (`/timeline-model.test.ts`, 2 tests) instead of an object key;
  the backend resolves and ownership-checks that reference on save and at render. `audio-panel.tsx` lists kits
  with `default_music_url`, inserts the layer, labels `brandkit:`/`library:` sources correctly, and no longer
  claims "file unavailable" for a reference it does not resolve itself.
- The estimate dialog is asserted to be read-only in the browser: cancelling leaves `generations`, project state,
  and `auth.user.credits` byte-identical.
- The two-context 409 path is browser-tested deterministically (second context's server action held in flight
  while the first saves), including "Load latest" adopting the newer document and the stored timeline being the
  first editor's, not the stale one.


### Phase 5 — Assets Library backend + pack (depends on 0, 1)

Files: catalog service/schema/router, sync script, manifest + rasters + sources, entitlements feature.

Accept: 38 static assets validate; `--check` passes; catalog returns only entitled media URLs; premium save
denied server-side; `library/` immutable upload verified; hidden/deprecated behaviour tested.

**Status 2026-11-15: pack created and validated locally; the `library/` upload is still blocked by
object-storage permissions.** Delivered:

- `backend/app/routers/assets_library.py` — `GET /assets/library` (registered in `main.py`): entitlement-aware
  premium locking that removes `media_key`/URLs entirely for locked assets, deprecated entries hidden,
  short-lived presigned URLs (900 s), category/`q`/`tier` filters, and `422 INVALID_ASSET_QUERY` for an unknown
  category instead of silently ignoring it. An empty manifest is a valid `200` with `count: 0`.
- `ProjectAssetRequest.kind: Literal["audio","image"]`, `EDITOR_IMAGE_MIME_TYPES` (PNG/JPEG/WebP; GIF excluded
  because the renderer draws one still frame), `GET /projects/{id}/assets?kind=`, a shared
  `_find_project_asset`, an 8 MiB `editor_image_max_bytes` ceiling, and per-type `ON CONFLICT` idempotency.
- Migration `0019_asset_image_key_unique` adds the partial unique index `uq_asset_project_image_key`
  (`type = 'image'`), mirroring `0018` for audio.
- Storage-failure classification in `services/storage/s3.py`: 403/expired/invalid-key responses now raise
  `StorageAccessDeniedError` (`503`) and transport/unexpected failures raise `StorageUnavailableError`, instead
  of `object_exists` reporting "missing" and jobs logging raw botocore text. The message never contains the
  object key. `AssetFileMissingError` is now actually raised for `NoSuchKey`.
- `backend/app/scripts/check_storage.py` (`python -m app.scripts.check_storage [--json]`) probes
  `s3:ListBucket` + read/write/delete under the V2 prefixes and exits 1 with the missing IAM action and remedy.

Verification (local): `tests/test_assets_library_api.py` **4 passed** (entitlement gating, locked assets carry
no media URL/key, paid unlock, filters/422, empty catalog); `tests/test_storage_errors.py` **15 passed**;
full backend unit suite **195 passed, 6 skipped** (skips are real-FFmpeg/Windows cases). Migration `0019`
applied to the local `vividgen` DB after backup `backend/backups/vividgen_20261113_pre_0019.dump` (162,582
bytes, SHA256 `C24186C8…893BE5F`); upgrade → verify → downgrade → verify → upgrade all passed; head and current
are `0019_asset_image_key_unique`. Live HTTP against the rebuilt `:8001`: catalog `200` (count 0, version
`2026.11.0`, 8 categories, premium false), bad category `422 INVALID_ASSET_QUERY`, `?kind=image` `200`,
`image/gif` `400 UNSUPPORTED_UPLOAD_TYPE`, foreign prefix `403 FORBIDDEN`, and a valid image upload `503
STORAGE_ACCESS_DENIED` with the actionable message and **no row created**.

**Root cause of the storage blocker (diagnosed, not worked around):** the configured AWS access key is a valid
SES-sending IAM user (`…-n-ses-sender`, account `653865282177`), not an S3 principal. Live probes: `HeadBucket`
403, `ListObjectsV2 AccessDenied`, `ListBuckets AccessDenied`, `HeadObject` 403 for real DB keys, presigned GET
403 (`AccessDenied`, well-formed URL), `PutObject`/`DeleteObject AccessDenied`, anonymous bucket GET 403.
`check_storage` exits 1 with all four capabilities denied. No MinIO/local substitute exists (the image cannot be
pulled in this environment), so the pack cannot be uploaded or validated here.

**Pack delivered (2026-11-15, local):** `backend/app/assets/library/manifest.json` (version `2026.11.1`) is the
38-entry starter pack: 33 WebP rasters (512², 960×540, or 1920×1080) plus 5 WAV sound effects, 1.88 MB total, 12
`featured_in_editor`, every entry `tier: "free"` and `license.kind: "original"` (attribution `Vivid Gen`). Categories:
6 backgrounds, 6 icons/stickers, 5 badges/CTA, 4 frames/borders, 4 titles/lower-thirds (`text_plate` + paired
`text_slot`), 3 pre-rendered 3D-style rasters, 5 overlays/effects, 5 procedural SFX.

- `backend/scripts/generate_library_originals.py` is the only source of media: Pillow for rasters (no FreeType text,
  no external fonts, no network) and stdlib `wave` + hand-written synthesis for SFX. It is deterministic
  (per-asset `random.Random(seed)`), so `--check` proves the committed bytes still match the manifest hashes.
- `backend/app/services/asset_library/schema.py` enforces the manifest contract (`extra="forbid"`, duplicate
  id/path detection, format/capability/category literals, raster dimensions, audio duration, commercial-use policy).
- `backend/app/scripts/sync_asset_library.py` validates every file (size cap 16 MB, sha256, magic bytes, WebP/PNG
  header dimensions, WAV duration via `wave`), refuses uncommercial or incomplete licences, publishes
  content-addressed keys `library/{id}/{sha256[:12]}.{format}` only when absent, never deletes, and defaults to a
  storage-free dry run (`--check`/`--upload` are explicit).
- `PROVENANCE.md` records construction and verification; `README.md` documents the pack; `STOCK_CANDIDATES.md` records
  the stock licence review gate. **Zero stock files were acquired or claimed**: Pexels terms were retrieved
  2026-11-15, Pixabay returned HTTP 403, and every candidate slot remains `pending_review` outside the manifest.
  Video clips and music beds remain contract decisions, not files: the schema has no video format, and curated music
  still needs a licensing review.

Verification (local): `python scripts/generate_library_originals.py --check` → **38 assets match the manifest**;
`python -m app.scripts.sync_asset_library` → **dry-run: 38 entries, 38 valid, 0 invalid**, no storage touched;
`pytest tests/test_asset_library.py tests/test_sync_asset_library.py tests/test_assets_library_api.py` → **69 passed**.
The suite covers missing files, hash/size/header/dimension/duration drift, renamed-extension files, duplicate ids and
paths, non-commercial and stock-without-licence entries, an attempted `review_status` field, repeated-sync
idempotency, unchanged old keys after a content change, per-asset failure isolation, and the CLI.

**Not done:** `library/` upload and read-back (`--upload`/`--check`) require working S3 write/read permission and were
deliberately not attempted; consequently no presigned thumbnail/media fetch, real-media overlay playback, or render
using a catalog asset has been verified. Brand-kit dynamic entries in the catalog payload are still not implemented.

### Phase 6 — Assets Library UI and render fidelity (depends on 2 + 5)

Files: `asset-library.tsx`, insert actions, preview canvas overlay rendering, inspector asset section.

Accept: search/filter/preview/insert/persist; export shows the same asset at the same slot/size (real ffmpeg
test + browser payload assertion); unsupported/missing asset errors surfaced; mobile/tablet layouts verified.

**Status: authoring UI implemented and browser-verified on 2026-11-13; upload and export fidelity remain blocked
by storage permissions.** Delivered:

- `frontend/src/components/projects/editor/asset-library.tsx` — Built-in / Your images tabs, debounced search,
  category chips, tier badge, locked premium cards (no preview URL, insert disabled), loading/empty/error states,
  and an 8 MB client-side guard. The empty manifest is stated explicitly ("No built-in assets are installed in
  this build") instead of rendering a blank panel.
- `preview-canvas.tsx` — draws image overlays by position/size/opacity/start time with a visible "media
  unavailable" notice when the presigned URL cannot be loaded, so a broken object never looks like a broken
  editor.
- `inspector.tsx` — overlay property editor (position, size, start, opacity), layer list with bring-forward /
  send-backward / remove, and a per-layer delete button.
- `editor-workspace.tsx` — catalog and project-image loading, URL/label maps, insert/patch/move handlers, and
  overlay layers removed with their clip.
- `frontend/src/actions/projects.ts` — `getAssetLibrary`, `LibraryAsset`, and kind-aware
  `listProjectAssets`/`registerProjectAsset` (audio vs image).

Verification (local): `npm run typecheck` clean; `npm run test:unit` **21 passed**; `npm run lint` exit 0 with
only pre-existing `<img>`/hook warnings; `npm run build` **succeeded** (`/projects/[id]` 42.1 kB, 178 kB first
load, 46 pages). `frontend/e2e/editor.spec.ts` now runs **7 tests, 7 passed in 2.3 min** against the built app
(`npm run start -- -p 3001`) and includes: empty-catalog honesty plus GIF rejection, overlay
insert → position/size/start/opacity → reorder → reload persistence → remove with the stored document asserted
(`assetLayers: []`), 768 px / 390 px layouts with reduced motion and no horizontal page overflow, and preview
failure assertions that require an actionable sentence while forbidding raw `An error occurred (403)`.

Re-verified 2026-11-14 with the fixture-based suite: **10 of 10 browser tests passed in 1.4 min**, unit
**23 passed**, `tsc --noEmit` clean, `next build` succeeded. Because the fixture now carries a completed master,
an approved plan, and a render task, the preview-pipeline test reaches real renderer work and asserts the honest
current classification (`… no longer available in object storage (read)` for the absent seeded object — the
identity can list keys but the object does not exist) while still forbidding raw botocore text. The
storage-denied wording remains accepted for an identity without read access.

Catalog integration re-checked 2026-11-15: `asset-library.tsx` lists/searches/filters the 38-entry catalog, keeps
user uploads in a separate tab, and now shows each asset's dimensions and licence kind on the card with full
provenance (tags, dimensions, licence, attribution) on hover. `audio-panel.tsx` lists the 5 catalog SFX with
duration and licence and inserts them as `library:{id}` audio layers; `e2e/editor.spec.ts` asserts
`33 available · 5 sounds`, search/category/no-match states, that SFX are absent from the visual insert list, and
that a catalog SFX persists to the stored timeline as `lib_sfx_whoosh_01`. **The browser suite was re-run on
2026-11-16** against a production Next build: the first attempt found the running API image still carried the empty
`2026.11.0` manifest (`0 available`), so `docker compose up -d --build api` rebuilt it with `2026.11.1`; after that,
`npx playwright test e2e/editor.spec.ts` passed **12/12** and `e2e/smoke.spec.ts` passed **3/3**. Two serial tests now
clear the stack they assert on (`assetLayers` in the catalog-sound test, `audioLayers` in the brand-kit test) so they
no longer inherit a neighbour's state.

Audio defects fixed 2026-11-15 (frontend only): catalog SFX now play in the approximate preview by resolving
`assetUrls[layer.assetId]` instead of requiring a project-upload row; the unlinked-audio notice ignores every
resolved reference; the selected-layer editor no longer reports a brand-kit or catalog reference as a missing file;
and `clampAudioLayerTiming()` keeps `start` inside the last frame (the renderer silently drops tracks starting at or
past `video_duration`) while enforcing `fadeIn + fadeOut <= duration` (the server rejects the save otherwise).
Unit tests grew from 25 to **28**.


**Not verified (blocked, not deferred by choice):** a real upload round-trip (the valid-image request returns
`503 STORAGE_ACCESS_DENIED` and no row is created), overlay playback with real pixels, and the ffmpeg export
fidelity check — all three need working object storage. The UI and the server-side validation are verified up
to that boundary.

### Phase 7 — Hardening and documentation

Accept: full suite (`pytest`, `ruff`, `tsc`, unit, Playwright, `next build`), real ffmpeg matrix, a11y and
reduced-motion pass, preview retention job tested, roadmap updated with evidence and remaining gates
(hosted provider/CDN verification, licensed music, fonts).

**Status 2026-11-15: partially done.** Local suite is green apart from one environment-dependent test — backend `pytest`
**228 passed, 73 skipped, 1 failed** (the failure is the existing admin-role test that needs Redis/PostgreSQL; neither
service was running), the three asset modules alone **69 passed**, frontend unit **28 passed** (re-run 2026-11-15
after the audio timing fixes), `tsc --noEmit` clean,
`npm run lint` exit 0 with pre-existing warnings only, `next build` succeeded. Editor Playwright was re-run on
2026-11-16: **12/12 editor + 3/3 smoke**, after rebuilding the API image so the container served the real 38-asset
manifest. Reduced-motion
and 390/768/1280 layouts are covered. Preview retention is covered too:
`tests/integration/test_editor_phase2.py::test_preview_cleanup_keeps_newest_retained_and_own_keys` proves the
newest-per-project window, the 7-day age window, and that a key outside the owner's `previews/` prefix is never
deleted (storage delete stubbed).

**Not done:** the real FFmpeg render matrix (needs working object storage to read real media) and every hosted
gate in §11. Accessibility is covered by the browser checks above, not by an automated a11y (axe) scan.

Dependencies: `0 → 1 → 2`; `3` needs `1`; `4` needs `2 + 3`; `5` needs `1`; `6` needs `2 + 5`; `7` last.

---

## 10. Explicitly deferred

- Keyframes, speed ramps, chroma key, masks, multi-track video, picture-in-picture, audio ducking controls.
- Wipe/dissolve and any transition beyond fade.
- Editable caption cues, caption styling per cue, manually authored captions.
- Free x/y drag, rotation, per-corner radius, snapping guides, layer rename/reparent.
- Animated stickers/Lottie in the renderer; GLB/glTF/3D interaction; video assets in the library.
- Music generation from a prompt inside the editor (the DAG task remains the only generator).
- Hosted marketplace, paid asset purchases, entitlement billing, usage metering for premium assets.
- Brand-colour recolouring of plates, font uploads, custom brand fonts in `drawtext`.
- Collaborative/multi-user editing; document history/undo beyond the single previous 409 response.
- User-facing master version browsing/restore. V1 keeps one current master pointer; every render job's output is
  retained immutably, but there is no UI to switch the pointer to an older export.

---

## 11. Deployment risks

| Risk | Mitigation |
| --- | --- |
| `xfade`/`acrossfade`/`drawtext`/`subtitles` or an encoder missing from the image | Verified in the actual `backend-api` image (FFmpeg `7.1.5-0+deb13u1`, `libx264`, native `aac`, DejaVu Sans/Serif). `services/media/preflight.py` + `python -m app.scripts.check_media_capabilities` fail the build/deploy with an actionable remedy instead of failing a render. |
| Longer CPU time for xfade/overlay re-encodes | Fade path only re-encodes when fades exist; preview capped; measure with the ffmpeg matrix; keep `job_timeout` aligned with `movie_assembly_max_seconds`. |
| `library/` deploy step forgotten | `--check` in CI + catalog returns `ASSET_FILE_MISSING` at render; startup log warns when the manifest version differs from S3 prefix contents. |
| Preview storage growth | Retention: last 3 per project + 7 days; cleanup job with ownership checks; previews excluded from exports. |
| S3/CloudFront behaviour differs from local | Presigning already used in prod; CloudFront branch unit-tested; verify in staging before calling it production-ready. |
| Migration on a live DB | Additive nullable columns + default; back up first; run during a quiet window; downgrade drops only the new columns/index. |
| Partial deploy (API new, worker old) | New timeline fields are ignored by the old builder (it already ignores `audioLayers`/`assetLayers`), so old workers render without the new features rather than crashing. Deploy workers before enabling the UI. |
| Entitlement feature addition affects existing plans | `premium_assets` added only to Creator/Studio, derived from `PLAN_CATALOG`; no per-user data migration; free users see locks. |
| Master replacement semantics | Every render writes an immutable `renders/{job}/master.mp4`; promotion is guarded by `services/editor/render_state.py` (completed + master + output + newer than current). Failed/preview/older jobs never replace the last good master. |
| Music licensing | Do not ship any track without a recorded licence; SFX are procedurally generated in-repo. |
| Fonts/typography drift | Verified fonts in the image are DejaVu Sans, DejaVu Sans Mono, DejaVu Serif; preflight requires Sans/Serif. Brand `font_family` may still fall back; preflight makes an absent family a deploy-time failure for the required set, and full brand-font handling is deferred. |

---

### Safe deployment order and rollback

1. **Back up the V2 database** (hosted PostgreSQL; local uses the inspected `0019` DB). Confirm the backup
   restores before changing schema.
2. **Run the additive migrations** `0017_render_snapshots` → `0018_asset_audio_key_unique` →
   `0019_asset_image_key_unique` (`alembic upgrade head`). Columns are nullable or defaulted and the indexes are
   additive; no data rewrite or reset. `0018`/`0019` are partial unique indexes, so confirm the target has no
   pre-existing duplicate `(project_id, user_id, s3_key)` rows per asset type before upgrading.
3. **Deploy the compatible worker first** (new `run_preview_render`, snapshot capture, immutable-master
   promotion). The old backend ignores the new columns, so it keeps rendering with the legacy path. Do not
   enable the editor UI yet.
4. **Deploy the backend** (`/assets/library`, v2 timeline save/409, preview endpoints, estimate).
5. **Deploy the frontend** and enable the Edit tab/preview controls.
6. **Hosted smoke tests**: `check_media_capabilities`, a free-user catalog read, a timeline save/409 round
   trip, a preview render that leaves `project.status` and credits untouched, then a master render that
   promotes only on success.

**Rollback**

- Workers/backend: redeploy the previous image. New columns are nullable and ignored by old code; old
  `output_s3_key` values remain valid.
- Database: `alembic downgrade` drops only the new columns/index. Do not delete immutable render outputs or
  `library/` objects.
- Frontend: revert to the previous build; the v2 document is forward-compatible because v1 fields are retained
  (`clips`, `textLayers`, `audioLayers`, `aspectRatio`, `zoom`, `selectedId`).
- Worker/application compatibility: an old worker must never be asked to interpret a v2-only feature it cannot
  render. The phase gate is: worker deployed and preflight-passed before the backend exposes preview/v2
  writes, and frontend enabled last.

### Deployment readiness checklist (hosted gates, not verified locally)

Everything below is a prerequisite for calling the editor production-ready. None of it was exercised by the
local runs recorded in this document.

| Gate | Required state | How to verify | Current local status |
| --- | --- | --- | --- |
| Object-storage principal | A dedicated IAM principal (not the SES sending user) with `s3:ListBucket` on the bucket and `s3:GetObject`/`s3:PutObject`/`s3:DeleteObject` on `uploads/`, `generations/`, `previews/`, `library/` | `python -m app.scripts.check_storage` exits 0 in the deployed image; run it in CI before a rollout and as a post-deploy smoke | **Fails.** The configured credential is a valid SES sender IAM user in account `653865282177`; every S3 call (`HeadBucket`, `ListObjectsV2`, `GetObject`, `PutObject`, `DeleteObject`, presigned GET, anonymous GET) returns 403. No real-media render is possible until the key is replaced. |
| Hosted PostgreSQL + Alembic | Restorable backup, then `alembic upgrade head` to `0019_asset_image_key_unique` in a quiet window | `alembic current`; `pg_indexes` shows `uq_asset_project_audio_key` and `uq_asset_project_image_key`; downgrade/upgrade rehearsed | Applied only to the local Docker `vividgen` DB after a verified dump; hosted DB untouched. |
| Redis, ARQ worker, scheduler | Reachable Redis; worker and scheduler images built from the same commit as the API; stale-job recovery active | Queue depth, worker heartbeats, `render_job` rows leaving `preparing`, scheduler retry logs | Local containers healthy; hosted topology unverified. |
| Render timeouts and retries | `job_timeout` aligned with `movie_assembly_max_seconds`; preview capped at 120 s/420p; failed jobs record `error` without flipping a playable project to `failed` | Force a failure in a staging project; confirm `RenderJob.status='failed'`, project stays `ready`, previous master pointer intact | Verified locally with the real worker; not with real media. |
| Secrets and configuration | Storage keys, `INTERNAL_API_SECRET`, Fal/Modal webhook secrets, `BETTER_AUTH_SECRET`, Polar settings present in the platform's secret store, never in images or logs | Startup configuration validation; log scan for keys/URLs | Local `.env` only; credential is wrong kind (see first row). |
| Catalog pack deployment | 38-entry manifest validated, media uploaded to immutable `library/{id}/{sha12}.{ext}` keys, `--check` in CI | `python -m app.scripts.check_storage` plus the library sync `--check`; `GET /assets/library` returns the expected counts | Manifest is intentionally empty (`2026.11.0`); no pack authored, and no `library/` writes are possible while storage is denied. |
| Hosted browser verification | Playwright against the deployed origin with a seeded (or disposable) account; no forged cookies | `PLAYWRIGHT_BASE_URL=https://… PLAYWRIGHT_E2E=1 npm run test:e2e` | Only `http://localhost:3001` has been run. |
| Observability and rollback | Structured API/job logs, render job error text without media keys, alert on repeated `STORAGE_ACCESS_DENIED`/`STORAGE_UNAVAILABLE`, documented image rollback | Inspect one failed render's logs; redeploy previous image; confirm old code reads the additive schema | Error classification now produces actionable codes; alerting/rollback not exercised. |

**Storage policy that satisfies the gate** (attach to the runtime principal; the Terraform in
`infra/terraform/iam.tf` generates exactly this, plus multipart permissions):

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "ListConfiguredBucketPrefixes",
      "Effect": "Allow",
      "Action": ["s3:ListBucket", "s3:GetBucketLocation"],
      "Resource": "arn:aws:s3:::BUCKET",
      "Condition": {
        "StringLike": {
          "s3:prefix": [
            "uploads", "uploads/", "uploads/*",
            "generations", "generations/", "generations/*",
            "previews", "previews/", "previews/*",
            "library", "library/", "library/*"
          ]
        }
      }
    },
    {
      "Sid": "ReadObjects",
      "Effect": "Allow",
      "Action": ["s3:GetObject"],
      "Resource": [
        "arn:aws:s3:::BUCKET/uploads/*",
        "arn:aws:s3:::BUCKET/generations/*",
        "arn:aws:s3:::BUCKET/previews/*",
        "arn:aws:s3:::BUCKET/library/*"
      ]
    },
    {
      "Sid": "WriteObjects",
      "Effect": "Allow",
      "Action": ["s3:PutObject", "s3:AbortMultipartUpload", "s3:ListMultipartUploadParts"],
      "Resource": [
        "arn:aws:s3:::BUCKET/uploads/*",
        "arn:aws:s3:::BUCKET/generations/*",
        "arn:aws:s3:::BUCKET/previews/*"
      ]
    },
    {
      "Sid": "DeletePreviewObjects",
      "Effect": "Allow",
      "Action": ["s3:DeleteObject"],
      "Resource": "arn:aws:s3:::BUCKET/previews/*"
    }
  ]
}
```

The runtime identity deliberately cannot write or delete `library/`: that prefix is deploy-only, via a
separate identity that can list/read/write `library/` and nothing else. Immutable library keys additionally
require that the deploy role is **not** granted object-lock bypass, and that the CDN (when configured) signs
with CloudFront keys rather than exposing the bucket. After the policy is attached, the exact acceptance test
is: `check_storage` exits 0, one uploaded PNG is registered through `POST /projects/{id}/assets?kind=image`,
one overlay appears in a preview render, and one master render with a real generated clip completes and
downloads.

Infrastructure is defined in `infra/terraform/`; see `docs/AWS_STORAGE_INFRASTRUCTURE.md` for the identity
findings and the provisioning blocker.


### Deployment precondition

Run `python -m app.scripts.check_media_capabilities` against the candidate worker image and record the output
with the release. A missing filter/encoder/font blocks the deploy; it is not a runtime warning.



## 12. Approved decisions (resolved questions)

All ten questions were answered on 2026-11-11:

1. **Per-shot estimate** — approved as a strictly read-only
   `GET /projects/{id}/shots/{shotId}/estimate` returning
   `{credits, credits_balance, estimated_provider_cost_usd, model_id, duration_seconds, basis}` computed with
   the existing `estimate_reservation`. It must not reserve, deduct, or write a ledger row.
2. **Preview cap** — approved at 120 s / 420p with a visible "Preview covers the first 2:00" note, a
   `truncated` flag in the job response, queue/concurrency limits, and retention cleanup. Never silent.
3. **Library storage** — approved: immutable `library/` S3 prefix, manifest + sync script, hash/dimension/
   format/missing validation. No media in `frontend/public`.
4. **Music/SFX** — approved: original procedural SFX only in v1. Music beds wait for verified commercial-use
   licensing and recorded attribution; the manifest/README policy is already enforced by the schema.
5. **3D naming** — approved: "3D-style · pre-rendered image", never "interactive 3D".
6. **Browser tests** — approved: Playwright dev dependency, `e2e/` scaffold, and a CI workflow. Manual release
   verification remains an additional check.
7. **Premium gating** — approved: add `premium_assets` to the existing Creator/Studio `PLAN_CATALOG`
   (no schema change, no payment integration), enforced server-side at catalog, save, and render.
8. **Master revisioning** — approved: one current master pointer, immutable per-job outputs/snapshots,
   promotion only from a valid completed render, failed/preview/older jobs cannot overwrite a newer export.
9. **Plate recolouring** — approved: neutral palettes in v1; brand-colour recolouring deferred.
10. **Timeline size cap** — approved: keep 500 KB with explicit server-side 413/422-style errors.

Remaining external inputs before production:

- hosted database backup + `0017` migration execution;
- hosted worker/backend/frontend deployment in the documented order and hosted smoke results;
- GitHub Actions execution (workflow scaffolded locally, not run on a hosted runner);
- commercial music licences (only if/when beds are added);
- hosted provider/CDN verification for presigned media and regeneration charging.

No commit or push is part of this plan.
