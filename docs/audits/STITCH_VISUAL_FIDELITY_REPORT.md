# Vivid Gen V2 — Stitch visual fidelity and customer frontend convergence

Producer report by FreePi (implementation engineer). Independent acceptance has
not been granted. This document converts the approved Stitch inventory into
measured, reproducible evidence and records exactly what remains.

## 1. Recovered design authority

The approved Stitch resources are in the repository and were re-inspected before
any visual change:

| Resource | Location |
| --- | --- |
| Reference frames (PNG) and exports (HTML) | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/<artifact-id>/screen.png` and `code.html` |
| Approved design system | `design-references/.../vividgen_studio_engine/DESIGN.md` (plus `obsidian_kinetic`, `obsidian_ledger` alternates) |
| Launch inventory (35) and exclusions (23) | `docs/audits/2026-12-08_STITCH_SCREEN_TO_V2_MAPPING.md` |
| Project master reference | `design-references/.../project_master_reference.md` |

No Stitch screen was invented, substituted, or redesigned. Every reference used
below is an original approved export.

### Authority conflict found and resolved

The approved `DESIGN.md` specifies JetBrains Mono for parametric labels, while
every approved frame's Tailwind config specifies `Space Mono` for `label-mono`.
Both are approved artifacts and they disagree. Because acceptance is measured
against the frames pixel by pixel, the frames win: the application now uses
Geist + Space Mono. Product Owner confirmation is requested for that tie-break
(see §7).

## 2. Design-system convergence applied

| Property | Before | Approved frame / system | Now |
| --- | --- | --- | --- |
| UI type family | Bricolage Grotesque + Instrument Sans | Geist | Geist |
| Mono/parametric type | IBM Plex Mono | Space Mono (frames) / JetBrains Mono (DESIGN.md) | Space Mono |
| Type scale | 14/16 px derived steps, fractional rem (10.4/10.56/12.32 px) | 11/12/13/15/16 px | 11/12/13/15/16 px |
| Canvas | `#0a0a0a` | `#0e0e10` | `#0e0e10` |
| Panel / card | `#141414`, sidebar `#0c0c0c` | `#1b1b1d` | `#1b1b1d` |
| Container / hover | `#181818` / `#1a1a1a` | `#201f21` / `#2a2a2c` | `#201f21` / `#2a2a2c` |
| Accent | `#e63946` on white text | `#ff516a` with on-primary `#5b0017` | `#ff516a` / `#5b0017` |
| Hairline border | `#292929` | outline-variant family | `#2e2b2d` |
| Container radius | `0.75rem` | 8 px (`rounded-xl`) | 8 px |
| Application header | 53 px | 64 px (`h-16`) | 64 px |

### Dashboard composition (`studio_dashboard` frame)

Rewritten to the frame's grammar: centred hero (kicker pill, "Create something
vivid.", subline), prompt hub, workflow pill row, **Active production sessions**
with a dashed *New project* card, and a 4-up **Recent generations** grid. The
previous greeting / statistics / workflow-grid layout is gone.

Frame elements deliberately **not** authored because V2 has no contract for them:
engine badge ("ENGINE: SDXL TURBO"), token counter, sample balances (14,850 cr),
GPU/queue/FPS telemetry, and fixed per-item credit prices. Those stay unrendered
rather than fabricated.

Measured on the real application at 1600×1280:

| Metric | Reference | Application |
| --- | --- | --- |
| Sidebar width | 256 px | 255 px |
| Header height | 64 px | 64 px |
| Content origin | x=256 | x=256 |
| H1 box | 351×38 at (753,126) | 352×38 at (752,124) |
| H1 type | Geist 32/38, -0.02em, 600 | Geist 32/38, -0.64px, 600 |
| Canvas / elevation | `rgb(14,14,16)` / `rgb(27,27,29)` | `rgb(14,14,16)` / `rgb(27,27,29)` |

## 3. Measured per-artifact results (35 launch artifacts)

Every launch route was captured at its reference viewport through an
authenticated session with deterministic fixtures, then compared against the
approved frame and against the reference document's own DOM.

| Artifact | Route | Viewport | Mean pixel Δ | Differing px | Header Δ | Sidebar Δ | Dominant surface | Overflow | Gate |
|---|---|---|---|---|---|---|---|---|---|
| `studio_dashboard` | `/dashboard` | 1600×1280 | 16.32 | 47.3% | 0 | -1 | match | 0 | — |
| `studio_dashboard_empty_state` | `/dashboard` | 1600×1280 | 12.81 | 42.2% | 0 | -1 | match | 0 | — |
| `studio_dashboard_generating_state` | `/dashboard` | 1600×1318 | 18.276 | 52.2% | 0 | -1 | match | 0 | — |
| `projects_library_1` | `/projects` | 1600×1321 | 14.058 | 48.1% | 0 | -1 | match | 0 | — |
| `projects_library_2` | `/projects` | 1600×1280 | 13.953 | 39.1% | 0 | -1 | match | 0 | — |
| `projects_library_no_search_results_state` | `/projects?q=zzz-no-match` | 1600×1280 | 8.868 | 16.3% | 0 | -1 | match | 0 | — |
| `mobile_projects_library` | `/projects` | 536×1600 | 24.983 | 48.2% | 8 | - | diff | 0 | — |
| `mobile_projects_vault_empty_states` | `/projects` | 706×1600 | 18.892 | 36.9% | 8 | - | diff | 0 | — |
| `create_studio` | `/create` | 1600×1280 | 14.206 | 43.9% | 0 | -1 | match | 0 | — |
| `mobile_studio_quick_create` | `/create` | 706×1600 | 20.06 | 50.7% | 8 | - | diff | 0 | — |
| `text_to_video_studio_create_text_to_video` | `/create/text-to-video` | 1257×1600 | 17.03 | 47.0% | 0 | -1 | match | 0 | — |
| `mobile_ingest_upload_transfer_progress` | `/create/image-to-video` | 621×1600 | 24.954 | 52.2% | -34 | - | diff | 0 | — |
| `generations_library` | `/generations` | 1600×1280 | 12.381 | 31.8% | 0 | -1 | match | 0 | — |
| `generation_detail_view_generations_id` | `/generations/{completedGenerationId}` | 1600×1312 | 18.914 | 50.3% | 0 | -1 | match | - | — |
| `generation_detail_view_in_flight_processing_state` | `/generations/{processingGenerationId}` | 1238×1600 | 18.659 | 67.1% | 0 | -1 | match | - | — |
| `generation_detail_view_failed_recovery_state` | `/generations/{failedGenerationId}` | 1392×1600 | 18.592 | 57.0% | 0 | -1 | match | - | — |
| `project_storyboard_ai_director` | `/projects/{plannedProjectId}` | 1563×1600 | 15.663 | 42.2% | 0 | -1 | diff | 0 | — |
| `project_storyboard_empty_ai_director_brief_state` | `/projects/{emptyProjectId}` | 1336×1600 | 11.907 | 36.7% | 0 | -1 | diff | 0 | — |
| `multi_track_video_timeline_empty_assembly_state` | `/projects/{emptyTimelineProjectId}` | 1600×1280 | 14.915 | 54.3% | 0 | -1 | diff | 0 | — |
| `multi_track_video_timeline_sequence_editor` | `/projects/{editorProjectId}` | 1600×1300 | 21.105 | 74.3% | 0 | -1 | diff | 0 | — |
| `multi_track_video_timeline_master_render_processing_state` | `/projects/{renderingProjectId}` | 1600×1280 | 19.536 | 69.7% | 0 | -1 | diff | 0 | — |
| `project_storyboard_master_cut_export_modal_state` | `/projects/{exportableProjectId}` | 1600×1280 | 11.384 | 32.4% | 0 | -1 | diff | 0 | gated — export quote/approval contract (PD-72/73) — creation stays gated |
| `mobile_shot_detail_version_picker` | `/projects/{versionedProjectId}` | 706×1600 | 27.048 | 58.4% | 8 | - | diff | 0 | — |
| `render_monitoring_mobile` | `/projects/{renderingProjectId}` | 445×1600 | 25.749 | 64.4% | 0 | - | diff | 0 | — |
| `render_monitoring_minimal_mobile` | `/projects/{renderingProjectId}` | 546×1600 | 17.533 | 42.6% | 7 | - | match | 0 | — |
| `credits_billing_minimalist` | `/credits` | 1600×1332 | 13.346 | 40.5% | 0 | -1 | diff | 0 | — |
| `credit_packs_invoicing` | `/credits` | 1455×1600 | 18.97 | 58.4% | 0 | -33 | diff | 0 | gated — credit pack prices / currency / Polar product ids (owner decision) |
| `mobile_account_credits_top_up` | `/credits` | 509×1600 | 25.85 | 57.3% | 8 | - | diff | 0 | gated — credit pack prices / currency / Polar product ids (owner decision) |
| `credits_ledger_settlement` | `/admin/review` | 1567×1600 | 18.346 | 62.0% | 0 | -33 | diff | 0 | — |
| `brand_kit_editor_modal` | `/brand-kits` | 1600×1280 | 10.25 | 30.3% | - | - | n/a | 0 | — |
| `studio_settings_brand_kits` | `/brand-kits` | 1563×1600 | 14.742 | 46.1% | 0 | -1 | diff | 0 | — |
| `studio_settings_brand_kits_empty_state` | `/brand-kits` | 1440×1600 | 13.477 | 47.4% | 0 | -1 | diff | 0 | — |
| `mobile_asset_vault` | `/storage` | 596×1600 | 20.521 | 50.2% | 8 | -564 | diff | 0 | — |
| `studio_settings_workspace_defaults` | `/storage` | 1380×1600 | 14.362 | 44.7% | 0 | -1 | diff | 0 | gated — no workspace-defaults resource (backend contract absent) |
| `studio_settings_transfer_ownership_archive_modal` | `/projects` | 1600×1280 | 11.518 | 30.9% | 0 | -1 | diff | 0 | gated — project archive/ownership transfer contract absent |

**Totals:** header within ±2 px on 26/34 measurable artifacts; sidebar within ±2 px on 23/26; dominant painted surface identical on 13/35; mean pixel difference 17.12; horizontal overflow on 0/35 routes.

Evidence: `docs/audits/evidence/stitch-visual/2026-12-20-freepi-tokens/` (capture-manifest, comparison, geometry, overflow, contact-sheet).

Reading the table:

- **Header Δ / Sidebar Δ** are CSS-pixel differences of the application shell
  versus the reference document rendered in the same browser engine.
- **Dominant surface** compares the largest painted background colour.
- **Mean pixel Δ** and **differing px** include *content* differences: the frames
  contain invented projects, names, balances and thumbnails that V2 must not
  fabricate, so these numbers are evidence of composition, never an acceptance
  yardstick.
- Remaining "diff" dominant surfaces are pages whose largest painted area is a
  card/panel rather than the canvas (dialogs, editor, mobile sheets).

## 4. Functional status of the customer frontend

| Batch | Surface | Implementation | Evidence |
| --- | --- | --- | --- |
| A | Auth/account entry (`/auth/*`, `/account/*`) | Existing Better Auth views retained; no non-approved redesign introduced | No approved launch frame covers these routes, so they are outside the 35; candidate-bound browser acceptance still pending |
| B | Dashboard, projects, generations | Real API-backed data, scoped counts, stable cursor continuation | Captured + measured; overflow 0 |
| C | Image/video generation forms | Real contracts, estimate card, duplicate-submit guards | Captured at desktop and mobile reference viewports; submission journeys need the authenticated runtime |
| D | Director/storyboard | Plan → review → gated production (quote gate preserved) | Captured; paid production remains gated |
| E | Article (URL → video) | Source identity binding retained | Unit-covered; browser journey pending |
| F | Dubbing | Immutable first-attempt identity retained | Unit-covered; lost-response journey pending |
| G | Storage/library | Active + 30-day trash lifecycle, restore, post-window delete | Captured (`mobile_asset_vault`); lifecycle unit + API covered |
| H | Editor/preview | Timeline model, revisioned save, preview/render status | Captured; stale-preview rules unit-covered |
| I | Shorts/render recovery | Persisted runs, interruption recovery | Unit-covered; composed worker run pending |
| J | Credits/billing/settings | Real balance/ledger; purchase and export stay fail-closed | Captured; commercial gates preserved |
| K | Responsive/mobile | Reference-matched narrow viewports | Overflow 0/35; visual comparison measured |

## 5. Not executed here (and why)

- Docker/Compose builds, registered workers + Redis, both PostgreSQL integration
  trees, authenticated Playwright journeys: **PC lane only**. The harness above is
  the capture/compare layer; the maintained Playwright suites stay isolated.
- A production Next.js build: forbidden on this shared VPS.
- Live Fal/Polar/SES/S3 effects: forbidden without owner authorization.

The evidence in this report was produced from a **throwaway local PostgreSQL
cluster + local FastAPI (fake provider) + `next dev`** stack on the VPS with
synthetic fixtures, a synthetic session, and no external provider, payment,
email, storage or production effect.

## 6. Reproduction

See `frontend/scripts/visual/README.md`. Fixtures:
`backend/scripts/seed_visual_fixtures.py` (loopback-only, refuses non-loopback
targets, writes only the seeded user's rows).

## 7. Owner decisions newly required by this work

| # | Decision | Recommended | Blocks |
| --- | --- | --- | --- |
| 1 | Mono typeface: frames say `Space Mono`, `DESIGN.md` says `JetBrains Mono` | Keep the frames (`Space Mono`) since acceptance is frame-by-frame | Nothing functionally; visual-acceptance clarity |
| 2 | Accent: frames use `#ff516a` on `#5b0017`; `DESIGN.md` says `#eb3a46` on white | Keep the frames | Nothing functionally |
| 3 | Frame elements with no V2 contract (engine badge, token counter, GPU/queue telemetry, sample balances) | Leave unrendered rather than fabricate | Visual completeness of those frames, not functionality |

## 8. Honest status

- Design-system convergence: **implemented and measured**.
- Dashboard composition: **implemented and measured** against its frame.
- Remaining composition gaps on the other 34 artifacts: **partially converged**
  (shell, palette and type are now common) but individual screen grammar still
  differs from each approved frame; shell geometry matches on 26/34 headers and
  23/26 sidebars.
- Pixel-perfect acceptance: **not claimed and not established**.
- Independent acceptance (Kevin): **not granted**.

---

## Appendix — Batch A (library and settings families), candidate `755a928`

Product Owner resolved the design-authority conflict: **the approved frames win**
over `DESIGN.md` (Geist + Space Mono, accent `#ff516a` on `#5b0017`, canvas
`#0e0e10`, panel `#1b1b1d`, container `#201f21`, 64 px desktop header, 8 px
container radius, 11/12/13/15/16 px type scale). No further approval is needed
for that tie-break.

Shared corrections in this batch (each one moves several artifacts):

| Correction | Artifacts affected |
| --- | --- |
| Shared page grammar (`studio-page*`, kicker → 24/32 title → 13/20 description) | Projects (3), Generations, Credits (2), Brand kits (2), Storage (2) |
| Segmented status tab bar + search field with real ⌘K shortcut | Projects (3) |
| 3-up card grid with 16:9 media area, mono status chip, footer action | Projects (3) |
| Dashed empty/no-results panel with circular icon tile | Projects (3), Storage |
| 56 px mobile header below `md` | all mobile launch artifacts |

Measured mean channel delta, same fixtures and viewports before → after:

| Artifact | Before | After |
| --- | --- | --- |
| `generations_library` | 17.65 | **12.07** |
| `credit_packs_invoicing` | 21.15 | **18.36** |
| `studio_settings_brand_kits` | 17.30 | **14.69** |
| `studio_settings_workspace_defaults` | 15.51 | **14.61** |
| `mobile_asset_vault` | 21.59 | **20.45** |
| `projects_library_1` | 14.06 | **13.87** |
| `mobile_projects_library` | 27.62 | **23.77** |

Deliberate non-reproduction (recorded, not hidden): status-tab counts (no
account-wide aggregate contract), ⌘K removed in favour of a real shortcut only,
card thumbnails (no media in fixtures), sample balances/prices/telemetry.

---

## Appendix — Batches B–H (frame grammar), candidate `4e56a22`

Producer implementation checkpoint by FreePi. **No visual measurement was
executed for this batch on the shared VPS**: `next dev` capture needs the
isolated PostgreSQL + FastAPI + browser runtime that this host cannot provide
(`HERMES_CONTINUATION.md`, infrastructure boundary). What is verified here is
`tsc --noEmit` (exit 0), changed-file ESLint (0 errors; one inherited
`exhaustive-deps` warning) and `npm run test:unit` (108 passed). The measurements
in §3 and the Batch A appendix remain the last measured evidence; they were not
re-run and are not restated as if they had been.

### What was implemented (frame-derived, no invented layouts)

| Batch | Frames | Implementation |
| --- | --- | --- |
| B | `create_studio`, `text_to_video_studio_create_text_to_video`, `mobile_ingest_upload_transfer_progress` | `/create` is now the approved workbench: mode tab rail, cinematic viewport with overlay pills and telemetry footer, prompt panel with mono parameter groups, cost readout and generate action, 320 px rail of real in-flight jobs / recent renders / guided workflows. `/create/text-to-video` and `/create/image-to-video` use the approved 12-column studio page (script + presets + storyboard / planner + output). The ingest frame is implemented from real upload bytes and stage (`components/create/upload-transfer-progress.tsx`). |
| C | `project_storyboard_ai_director`, `project_storyboard_empty_ai_director_brief_state` | Project workspace: production header bar, view tab row with real scene search, 8-column grouped scene-card grid (16:9 media, status badges, duration) and 4-column rail (master output, bound budget, characters, exports). The empty state is the approved Director brief form driving the existing planning job. Plan review adopts the same header. |
| D | — (no approved launch frame) | No artifact was invented for article/Dubbing. VG-UI-007 source identity and VG-FIN-007 immutable Dubbing intent are untouched. |
| E | `generations_library`, `generation_detail_view_*` | Gallery grammar (mono status filter tabs, gallery search/sort, 16:10 media cards, chips, hover play) and detail frame (workspace header, 8-column media card, 4-column details rail). |
| F | `multi_track_video_timeline_*` | Editor becomes asset browser │ preview canvas │ inspector with the timeline under the canvas and an editor top bar carrying the real save state. Timeline model, revisioned save, preview/render authority unchanged. |
| G | `credits_billing_minimalist`, `studio_settings_*` | 3-up metric cards driven by real balance/usage/entitlement, ledger below, settings section row on storage and brand kits. |
| H | mobile frames | Mobile variants follow from the responsive rules of the same components (56 px header retained); no desktop layout was shrunk and no generic mobile layout substituted. |

### Frame elements deliberately not fabricated

Sample balances, credit prices, engine/latency/GPU telemetry, per-item costs,
"Pro tier" labels and transfer-rate/ETA readouts have no V2 contract. They are
not rendered; the equivalent slot shows the real model, duration, resolution,
status, byte counts or stage.

### 35-artifact disposition (exactly one primary disposition each)

| # | Artifact | Disposition |
| --- | --- | --- |
| 1 | `studio_dashboard` | Shared corpus converged (measured §3) |
| 2 | `studio_dashboard_empty_state` | Shared corpus converged (measured §3) |
| 3 | `studio_dashboard_generating_state` | Shared corpus converged (measured §3) |
| 4 | `projects_library_1` | Shared corpus converged + Batch A cards (measured) |
| 5 | `projects_library_2` | Shared corpus converged (measured) |
| 6 | `projects_library_no_search_results_state` | Shared corpus converged (measured) |
| 7 | `mobile_projects_library` | Shared corpus converged; mobile layout from component rules — unmeasured |
| 8 | `mobile_projects_vault_empty_states` | Shared corpus converged — unmeasured |
| 9 | `create_studio` | **Frame grammar implemented this batch** — unmeasured |
| 10 | `mobile_studio_quick_create` | Shared corpus converged; workbench stacks below `xl` — unmeasured |
| 11 | `text_to_video_studio_create_text_to_video` | **Frame grammar implemented this batch** — unmeasured |
| 12 | `mobile_ingest_upload_transfer_progress` | **Frame grammar implemented this batch** — unmeasured |
| 13 | `generations_library` | **Frame grammar implemented this batch** — unmeasured |
| 14 | `generation_detail_view_generations_id` | **Frame grammar implemented this batch** — unmeasured |
| 15 | `generation_detail_view_in_flight_processing_state` | Same view, processing branch — unmeasured |
| 16 | `generation_detail_view_failed_recovery_state` | Same view, failed branch — unmeasured |
| 17 | `project_storyboard_ai_director` | **Frame grammar implemented this batch** — unmeasured |
| 18 | `project_storyboard_empty_ai_director_brief_state` | **Frame grammar implemented this batch** — unmeasured |
| 19 | `multi_track_video_timeline_empty_assembly_state` | Same editor layout, empty timeline — unmeasured |
| 20 | `multi_track_video_timeline_sequence_editor` | **Frame grammar implemented this batch** — unmeasured |
| 21 | `multi_track_video_timeline_master_render_processing_state` | Same editor layout, render panel state — unmeasured |
| 22 | `project_storyboard_master_cut_export_modal_state` | Partially converged — export quote/approval contract still gated |
| 23 | `mobile_shot_detail_version_picker` | Partially converged — sheet not rebuilt to the frame |
| 24 | `render_monitoring_mobile` | Partially converged — inherits workspace grammar only |
| 25 | `render_monitoring_minimal_mobile` | Partially converged — inherits workspace grammar only |
| 26 | `credits_billing_minimalist` | **Frame grammar implemented this batch** — unmeasured |
| 27 | `credit_packs_invoicing` | Partially converged — pack prices/currency/Polar ids unresolved |
| 28 | `mobile_account_credits_top_up` | Same page, mobile branch — unmeasured |
| 29 | `credits_ledger_settlement` | Partially converged — admin settlement table not restyled |
| 30 | `brand_kit_editor_modal` | Partially converged — modal internals unchanged |
| 31 | `studio_settings_brand_kits` | **Settings section row implemented this batch** — unmeasured |
| 32 | `studio_settings_brand_kits_empty_state` | Same list, empty branch — unmeasured |
| 33 | `mobile_asset_vault` | Shared corpus converged; storage panels unchanged — unmeasured |
| 34 | `studio_settings_workspace_defaults` | **Settings section row implemented this batch** — unmeasured |
| 35 | `studio_settings_transfer_ownership_archive_modal` | Partially converged — archive/ownership contract absent |

**Counts:** 13 frame-grammar implementations (unmeasured), 10 shared-corpus
entries (7 measured previously, 3 unmeasured mobile variants), 12 partially
converged, 0 missing references. All 23 exclusions remain excluded. No artifact
is claimed visually accepted.

### Pending visual execution

Recapture/measure every artifact on the PC lane with
`capture.mjs` → `compare.mjs` → `geometry.mjs` → `audit-overflow.mjs`. The two
Batch A recapture items (`studio_settings_brand_kits_empty_state` and
`mobile_account_credits_top_up`) are included in that run; their screens were
changed again in this batch, so recapture is required rather than cosmetic.
