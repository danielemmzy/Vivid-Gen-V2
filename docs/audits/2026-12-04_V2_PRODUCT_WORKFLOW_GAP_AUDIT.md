# Vivid Gen V2 — Product, Screens, Workflow, API & Backend Gap Audit

**Status: substantial source and design audit; not exhaustive; runtime behavior unverified.** This report does not overwrite or supersede prior findings. It records a fresh review of the current working tree, the Stitch export, frontend routes/actions, FastAPI routers/services/workers/models/migrations, roadmap and existing test inventory. It does not claim that every individual UI control has a complete end-to-end verified trace.

- Repository: `C:\Users\SAMSUNG\Documents\Vivid-Gen-V2` (V2 only).
- Stitch project: **FinOps SaaS Screen Redesign**, ID `2700944911601394913`.
- Export: `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/`.
- Report date: 2026-12-04. Evidence is static source and local file inspection only.
- This path was absent before creation. Existing `docs/audits/STITCH_FRONTEND_BACKEND_GAP_AUDIT.md` is preserved.

## 1. Executive summary

V2 has a more complete product foundation than the 2026-11 Stitch checkpoint described. The current tree contains authenticated generation actions, quote/approval snapshots, credit reservations/refunds, attempt records, provider callbacks, a short-lived worker submission claim, stale-job reconciliation, planning jobs, project/shot/version APIs, persisted editor timeline, render jobs and exports. These are implementation findings, not verified runtime guarantees; no tests or services were run.

The Stitch export depicts a much broader product than this V2 repository implements. Team seats/roles, API key lifecycle, configurable outgoing webhooks, provider invoices and gross-margin reconciliation, detailed compute telemetry, mobile camera/multipart ingest, asset-vault navigation, rich brand-kit editing, auto-refill/subscriptions/invoices and extended editor/render controls have no matching user-facing V2 route/service as reviewed. Adjacent APIs (usage summary, production DAG, asset library, brand-kit CRUD, private S3 presigning) do not imply that the mockup behavior is implemented.

Highest-priority findings:

1. **Confirmed source gap:** frontend generation actions omit `Idempotency-Key`. Backend handlers accept it optionally and the model has a unique `(user_id, idempotency_key)` constraint, but normal UI submits are not deduplicated. Double-click/retry can create separate jobs/reservations.
2. **Risk/blocked:** ambiguous provider submission outcome deliberately holds credits and avoids an unsafe retry/refund, but the reconciler marks it for operator reconciliation and does not resolve the outcome. No user-facing/operator resolution route was found in the router inventory; a case can remain held.
3. **Mock telemetry mismatch:** generation response has status, error, credits, costs and output fields, not live step %, ETA, GPU node/VRAM/FPS/loss, raw logs or frame detail. Render/production APIs expose some persisted task/progress state, not the Stitch hardware/cloud telemetry.
4. **Missing product surfaces:** no matching team/member, API-key/outbound-webhook, provider-invoice dashboard, camera ingest, vault page, subscription/invoicing, custom domain or storage-policy settings routes were found.
5. **Export scope:** V2 supports limited aspect-ratio variants for a ready project master. Source runs export rendering in the service request path; there is no demonstrated queued progress/retry UI, per-platform metadata, invoice bundle, or quality-gate contract matching Stitch.

**Conclusion:** V2 implements a real generation and multi-scene workflow, but the Stitch screens cannot be treated as evidence of the current product. This is a gap baseline, not production-readiness approval.

## 2. Evidence and preservation

Captured baseline: branch `codex/performance-integration-clean`, HEAD `f3054c75c58bfb4faffa800772f7057fcfe99d60`. Working tree already extensively dirty: ~94 tracked files changed and numerous untracked files, including `.venv`, archives, Alembic `0015`–`0019`, backend/frontend changes, recovered tests and docs; `AGENTS.md` is modified. No Git operation or application file edit occurred. No Docker/service/worker/DB/provider/AWS access occurred.

Inventory: 27 frontend `page.tsx` files, four Next route handlers, 98 frontend component files, 12 server-action modules, 16 FastAPI router modules and 92 route decorators (product routes mounted under `/api/v1`; health is unprefixed). Static control search produced 526 raw matches across app/components; this is not a unique-control count. 72 test/spec files were inventoried; zero run.

Stitch contains 54 `code.html`, 58 PNG, three `DESIGN.md` and `project_master_reference.md` (116 files), plus companion ZIP (117 artifacts). Every one of the 54 paired screenshots was visually inspected and every HTML was read in the prior checkpoint. Four unpaired PNGs were inspected: `screenshot_15.png` (Soft UI dashboard), `screenshot_18.png` (Soft UI profile), `screenshot_275.png` (alternate VividGen home reference), `screenshot_276.png` (third-party session dashboard). They are not additional Vivid Gen screens. Stitch HTML is static prototype code; it is not the running Next app.

Existing `docs/audits/STITCH_FRONTEND_BACKEND_GAP_AUDIT.md` is a partial audit, ~75 KB, and remains unchanged. Its no-idempotency finding is confirmed; current source adds approval snapshots, worker claims and reconciliation safeguards absent from its initial analysis. Earlier suspicion of export route mismatch is contradicted: frontend `/projects/${id}/exports` matches backend router prefix `/projects/{project_id}/exports`. `docs/PRODUCTION_ROADMAP.md` reports DB observations only through migration 0018; current tree has migration files through 0019. This audit did not query DB, so applied migration state is unknown.

## 3. Screen coverage matrix

The previous audit’s screen inventory is reproduced verbatim in the following table as the 54-screen identity/control baseline. Its route match column means adjacent purpose only, not parity. The visual review in this audit confirms that many displayed metrics, controls and statuses are mock data. See sections 4–7 for actual action/API mapping and unsupported claims.

| # | Export folder / screen | Screen/state represented | Visible surface and likely flow | V2 route match (source-level) |
|---:|---|---|---|---|
| 1 | `brand_kit_editor_modal` | Brand Kits & Production Design; Cyberpunk Noir Production; Identity Baseline | homeHome; auto_awesomeCreate; perm_mediaGenerations; folderProjects; account_balance_walletBilling; settingsSettings | Analogous: /brand-kits; editor/state parity unverified |
| 2 | `create_studio` | create studio | homeHome; add_circleCreate; grid_viewGenerations; folder_openProjects; credit_cardBilling; settingsSettings | Analogous: /dashboard or /create; exact screen parity unverified |
| 3 | `credit_packs_invoicing` | Credit Packs, Top-Ups & Invoicing; Available Credit Packages & Top-Ups; Tier 1 Starter Pack | account_balance_walletCredits & Ledger; data_usageUsage & Metering; sync_altProvider Cost Reconciliation; receipt_longCredit Packs & Invoicing; speedDashboard; movieAI Director / Projects | Analogous: /credits; specific design parity unverified |
| 4 | `credits_billing_minimalist` | Credits & Billing; Top-up Packs | homeHome; auto_awesomeCreate; grid_viewGenerations; credit_cardCredits & Billing; settingsSettings; help | Analogous: /credits; specific design parity unverified |
| 5 | `credits_ledger_settlement` | Credits Ledger & Financial Settlement; Purchase Credit Top-Up Pack | account_balance_walletCredits & Ledger; data_usageUsage & Metering; sync_altProvider Cost Reconciliation; receipt_longCredit Packs & Invoicing; speedDashboard; movieAI Director / Projects | Analogous: /credits; specific design parity unverified |
| 6 | `generation_detail_view_failed_recovery_state` | Inference Halted: CUDA Out of Memory at Latent Diffusion Step 24/30 | homeHome; add_circleCreate; grid_viewGenerations; folder_openProjects; credit_cardBilling; settingsSettings | Analogous: /generations/[id]; state parity unverified |
| 7 | `generation_detail_view_generations_id` | Cyberpunk Neon Rain Alleyway - Cinematic 4K Pan | homeHome; add_circleCreate; grid_viewGenerations; folder_openProjects; credit_cardBilling; settingsSettings | Analogous: /generations/[id]; state parity unverified |
| 8 | `generation_detail_view_in_flight_processing_state` | generation detail view in flight processing state | homeHome; add_circleCreate; grid_viewGenerations; folder_openProjects; credit_cardBilling; settingsSettings | Analogous: /generations/[id]; state parity unverified |
| 9 | `generations_library` | Asset Title | homeHome; add_circleCreate; grid_viewGenerations; folder_openProjects; credit_cardBilling; settingsSettings | Analogous: /generations; state parity unverified |
| 10 | `invite_member_modal_drawer` | Studio Settings; Role Matrix & Engine Permissions; Enterprise Security | homeHome; auto_awesomeCreate; perm_mediaGenerations; folderProjects; account_balance_walletBilling; settingsSettings | No exact route found in route inventory |
| 11 | `invite_member_modal_seat_limit_reached_state` | Team & Access Controls; Studio Seat Capacity Reached lock | homeHome; auto_awesomeCreate; perm_mediaGenerations; folderProjects; account_balance_walletBilling; settingsSettings | No exact route found in route inventory |
| 12 | `invite_member_modal_validation_error_state` | Team & Access Controls; Invite Studio Collaborator | homeHome; auto_awesomeCreate; perm_mediaGenerations; folderProjects; account_balance_walletBilling; settingsSettings | No exact route found in route inventory |
| 13 | `mobile_account_credits_top_up` | 1,420 | notifications; person; Aether Noir expand_more; check; Change; flash_on Top Up 2,500 CR • $60 via Apple Pay | Analogous: /credits; specific design parity unverified |
| 14 | `mobile_asset_vault` | Vault | notifications; search; checklist; cloud_upload; delete_sweep; video_camera_back All (142) | Partial responsive candidate; no mobile-specific route established |
| 15 | `mobile_batch_multi_take_ingest_queue` | Camera Ingest Sheet | close; select_all SELECT ALL; settings; play_arrow; more_vert | Partial responsive candidate; no mobile-specific route established |
| 16 | `mobile_camera_ingest_active_recording_state` | Camera Ingest Sheet | close; 0.5x 18mm; 1.0x 35mm Cine; 2.0x 70mm; 5.0x 135mm; photo_camera STILL | Partial responsive candidate; no mobile-specific route established |
| 17 | `mobile_camera_ingest_network_drop_local_buffer_state` | Camera Ingest Sheet | close; 0.5x 18mm; 1.0x 35mm Cine; 2.0x 70mm; 5.0x 135mm; photo_camera STILL | Partial responsive candidate; no mobile-specific route established |
| 18 | `mobile_camera_ingest_paused_hold_state` | Camera Ingest Sheet | close; 0.5x 18mm; 1.0x 35mm Cine; 2.0x 70mm; 5.0x 135mm; photo_camera STILL | Partial responsive candidate; no mobile-specific route established |
| 19 | `mobile_camera_video_ingest_sheet` | Camera Ingest Sheet | close; Live Camera; folder_open Device Files; auto_awesome_motion Multi-Drop; 0.5x; 1.0x | Partial responsive candidate; no mobile-specific route established |
| 20 | `mobile_ingest_all_pipeline_stages_ready` | Take_03_Scene04B_ProRes.mov | close; play_arrow; Add to Timeline & Open Sequence arrow_forward; info View Metadata; fork_right Fork as Asset; folder_special Open in Asset Vault | Partial responsive candidate; no mobile-specific route established |
| 21 | `mobile_ingest_completed_processing` | mobile ingest completed processing | close; view_timeline Append to Timeline Seq 01 // Shot 04 (Next Cut Point); inventory_2 Store in Vault Only Archive without sequence commit; tune Inspect Metadata; Open Sequence arrow_forward; KEEP PROCESSING IN BACKGROUND (CONTINUE SHOOTING) | Partial responsive candidate; no mobile-specific route established |
| 22 | `mobile_ingest_device_files_batch_staging` | Camera Ingest Sheet | close; Live Cam; Device Files; Multi-Drop; delete_sweep | Partial responsive candidate; no mobile-specific route established |
| 23 | `mobile_ingest_pipeline_failure_resync_state` | mobile ingest pipeline failure resync state | close; replay; Review Pipeline; Commit Artifacts | Partial responsive candidate; no mobile-specific route established |
| 24 | `mobile_ingest_upload_transfer_progress` | Camera Ingest Sheet | close; pause Pause Ingest; picture_in_picture_alt Background; cancel Cancel Batch Transfer; Dismiss | Partial responsive candidate; no mobile-specific route established |
| 25 | `mobile_projects_library` | Projects; The Signal • Ep 1; Neon Drift • Commercial | notifications; search; tune; add New; close; All (8) | Analogous: /projects; responsive/state parity unverified |
| 26 | `mobile_projects_vault_empty_states` | No productions yet; Vault is clear | notifications; person; PROJECTS (0); VAULT (0); add New Production; photo_camera RAW Reel MP4/MOV | Partial responsive candidate; no mobile-specific route established |
| 27 | `mobile_shot_detail_version_picker` | Shot Details; Shot 03 • Monolith | arrow_back; person; compare A/B; ios_share; more_vert; play_arrow | Partial candidate: /projects/[id]; feature/state parity unverified |
| 28 | `mobile_studio_quick_create` | Storyboard; Text to Video; Restyle Lab | notifications; All; Video; Image; Storyboard; mic | Partial responsive candidate; no mobile-specific route established |
| 29 | `multi_track_video_timeline_empty_assembly_state` | Sequence Empty — Ready for Assembly | grid_viewHome; auto_videocamCreate; historyGenerations; video_libraryProjects; credit_cardBilling; tuneSettings | Partial candidate: /projects/[id]; feature/state parity unverified |
| 30 | `multi_track_video_timeline_master_render_processing_state` | Rendering Master Cut — Sci-Fi Short: Episode 1 | grid_viewHome; auto_videocamCreate; historyGenerations; video_libraryProjects; credit_cardBilling; tuneSettings | Partial candidate: /projects/[id]; feature/state parity unverified |
| 31 | `multi_track_video_timeline_sequence_editor` | multi track video timeline sequence editor | grid_viewHome; auto_videocamCreate; historyGenerations; video_libraryProjects; credit_cardBilling; tuneSettings | Partial candidate: /projects/[id]; feature/state parity unverified |
| 32 | `project_storyboard_ai_director` | project storyboard ai director | homeHome; auto_awesomeCreate; perm_mediaGenerations; folderProjects; account_balance_walletBilling; settingsSettings | Partial candidate: /projects/[id]; feature/state parity unverified |
| 33 | `project_storyboard_empty_ai_director_brief_state` | AI Director: Multi-Scene Production Brief | homeHome; auto_awesomeCreate; perm_mediaGenerations; folderProjects; account_balance_walletBilling; settingsSettings | Partial candidate: /projects/[id]; feature/state parity unverified |
| 34 | `project_storyboard_master_cut_export_modal_state` | Render & Export Master Cut | homeHome; auto_awesomeCreate; perm_mediaGenerations; folderProjects; account_balance_walletBilling; settingsSettings | Partial candidate: /projects/[id]; feature/state parity unverified |
| 35 | `projects_library_1` | Projects Library; No production projects yet; Quick-Start Production Templates | homeHome; add_circleCreate; grid_viewGenerations; folder_openProjects; credit_cardBilling; settingsSettings | Analogous: /projects; responsive/state parity unverified |
| 36 | `projects_library_2` | Projects Library; Sci-Fi Short: Episode 1 – The Signal; Cyberpunk Noir Commercial | homeHome; add_circleCreate; grid_viewGenerations; folder_openProjects; credit_cardBilling; settingsSettings | Analogous: /projects; responsive/state parity unverified |
| 37 | `projects_library_no_search_results_state` | Projects Library; No projects matching "quantum-realm-hologram" | homeHome; add_circleCreate; grid_viewGenerations; folder_openProjects; credit_cardBilling; settingsSettings | Analogous: /projects; responsive/state parity unverified |
| 38 | `provider_cost_reconciliation` | Provider Cost Reconciliation & Gross Margin | account_balance_walletCredits & Ledger; data_usageUsage & Metering; sync_altProvider Cost Reconciliation; receipt_longCredit Packs & Invoicing; speedDashboard; movieAI Director / Projects | No exact route found in route inventory |
| 39 | `render_monitoring_minimal_mobile` | The Signal • Ep 1; Pipeline Stages | notifications; terminal Logs; radar Background Monitor; close Cancel Job; memory Renders; folder_data Projects | Partial candidate: /projects/[id]; feature/state parity unverified |
| 40 | `render_monitoring_mobile` | Pipeline Execution Graph; Audio Mix & LUFS Normalization; Neural Frame Interpolation | terminal Cloud Logs; visibility Background Monitor; cancel Abort Render & Refund 150 CR; memoryRenders; folder_dataProjects; perm_mediaVault | Partial candidate: /projects/[id]; feature/state parity unverified |
| 41 | `studio_dashboard` | Create something vivid.; Recent generations | homeHome; add_circleCreate; grid_viewGenerations; folder_openProjects; credit_cardBilling; settingsSettings | Analogous: /dashboard or /create; exact screen parity unverified |
| 42 | `studio_dashboard_empty_state` | Create something vivid.; Recent generations; No generations yet | homeHome; add_circleCreate; grid_viewGenerations; folder_openProjects; credit_cardBilling; settingsSettings | Analogous: /dashboard or /create; exact screen parity unverified |
| 43 | `studio_dashboard_generating_state` | Create something vivid.; Recent generations | homeHome; add_circleCreate; grid_viewGenerations; folder_openProjects; credit_cardBilling; settingsSettings | Analogous: /dashboard or /create; exact screen parity unverified |
| 44 | `studio_settings_api_webhooks` | Studio Settings; Active Studio API Keys; Real-time Webhook Subscriptions | homeHome; auto_awesomeCreate; perm_mediaGenerations; folderProjects; account_balance_walletBilling; settingsSettings | No exact route found in route inventory |
| 45 | `studio_settings_brand_kits` | Studio Settings; Cyberpunk Noir Production; Commercial Product Reel | homeHome; auto_awesomeCreate; perm_mediaGenerations; folderProjects; account_balance_walletBilling; settingsSettings | Analogous: /brand-kits; editor/state parity unverified |
| 46 | `studio_settings_brand_kits_empty_state` | No Brand Kits created yet; Commercial Social Reel; Cinematic Sci-Fi & Noir | homeHome; auto_awesomeCreate; perm_mediaGenerations; folderProjects; account_balance_walletBilling; settingsSettings | Analogous: /brand-kits; editor/state parity unverified |
| 47 | `studio_settings_edit_member_permissions_drawer` | Studio Members & Governance; Elena Rostova | homeHome; auto_awesomeCreate; perm_mediaGenerations; folderProjects; account_balance_walletBilling; settingsSettings | No exact route found in route inventory |
| 48 | `studio_settings_team_access` | Studio Settings; Role Matrix & Engine Permissions; Enterprise Security | homeHome; auto_awesomeCreate; perm_mediaGenerations; folderProjects; account_balance_walletBilling; settingsSettings | No exact route found in route inventory |
| 49 | `studio_settings_team_access_empty_state` | Studio Settings; Collaborate seamlessly across your generative productions; Role Matrix & Permission Tiers | homeHome; auto_awesomeCreate; perm_mediaGenerations; folderProjects; account_balance_walletBilling; settingsSettings | No exact route found in route inventory |
| 50 | `studio_settings_transfer_ownership_archive_modal` | Workspace & Defaults; Cluster Identifiers; Generation Defaults | homeHome; auto_awesomeCreate; perm_mediaGenerations; folderProjects; account_balance_walletBilling; settingsSettings | No exact route found in route inventory |
| 51 | `studio_settings_unsaved_changes_dns_conflict_state` | Workspace Architecture; Custom Studio Subdomain; Default Generation Pipeline | homeHome; auto_awesomeCreate; perm_mediaGenerations; folderProjects; account_balance_walletBilling; settingsSettings | No exact route found in route inventory |
| 52 | `studio_settings_workspace_defaults` | Studio Settings; Studio Identity & Domain; Generative Engine & Model Routing | homeHome; auto_awesomeCreate; perm_mediaGenerations; folderProjects; account_balance_walletBilling; settingsSettings | No exact route found in route inventory |
| 53 | `text_to_video_studio_create_text_to_video` | text to video studio create text to video | homeHome; add_circleCreate; grid_viewGenerations; folder_openProjects; credit_cardBilling; settingsSettings | Direct candidate: /create/text-to-video; flow parity unverified |
| 54 | `usage_compute_metering` | Usage & Compute Metering; Compute Distribution by Model Family; Audit & Job Trace | account_balance_walletCredits & Ledger; data_usageUsage & Metering; sync_altProvider Cost Reconciliation; receipt_longCredit Packs & Invoicing; speedDashboard; movieAI Director / Projects | Analogous: /credits usage panel; exact parity unverified |

## 4. Frontend routes, actions and control audit

### Route families

The 27 page files cover landing; Better Auth `/auth/[authView]` and `/account/[accountView]`; `/dashboard`; `/create` and 15 tool routes (`ads`, `audio-replace`, `avatar`, `dubbing`, `image-to-image`, `image-to-video`, `podcast`, `presentation`, `product-video`, `shorts`, `text-to-image`, `text-to-video`, `translate`, `url-to-video`, `youtube`); `/generations`, `/generations/[id]`; `/projects`, `/projects/[id]`; `/brand-kits`; `/credits`; `/customer-portal`. Four Next route handlers include Better Auth, account export, `/api/fal`, `/api/inngest`. Both callback/queue compatibility routes return HTTP 410 in current source; they are retired, not active handlers. FastAPI registers its routers in `backend/app/main.py:208-222`; `backend/app/core/config.py:11` sets `/api/v1`.

### Action-to-endpoint coverage

| UI action family | Frontend action functions | Current backend endpoints | Contract finding |
|---|---|---|---|
| Generation and estimates | `actions/generation.ts`: estimate, text/image/video generation, avatar, translation, audio replacement, detail/list/cancel | `/models/estimate`; POST `/generations/{text-to-image,image-to-image,text-to-video,image-to-video,avatar,video-translation,audio-replace}`; GET list/item; PATCH title; POST cancel | Request methods and primary bodies align with schemas. **No action sends `Idempotency-Key`.** List is limit/offset only. Response has no live telemetry fields. |
| Uploads | `getPresignedUrl`, generation modal direct S3 PUT | POST `/uploads/presign`; project asset registration POST `/projects/{id}/assets` | Verified-email presign and separate project asset registration exist. No generic upload completion API; S3 object state/ACL/type/expiry not verified. Stitch multipart, pause, offline buffer and camera flows absent. |
| Credits | `getCreditBalance`, `getCreditTransactions`, `getCreditPackages` | GET `/credits/balance`, `/transactions`, `/packages`; internal purchase grant POST `/purchase` | Top-up config filters against three public Polar product IDs. No transaction paging/filter/export, auto-refill, tax invoice or subscription action. |
| Brand kits | `listBrandKits`, `createBrandKit`, `deleteBrandKit` | GET/POST/PATCH/DELETE `/brand-kits`, GET item | Backend supports detail/PATCH, but current action module exposes no edit/PATCH action. Mock default/duplicate/autosave/editor field mapping is incomplete. |
| Projects/editor | `actions/projects.ts`: list/detail/create/update; characters/shots; assets; timeline save; render/preview/status; versions/estimate/select/submit/regenerate; cancel | `/projects` GET/POST; `/{id}` GET/PATCH; characters/shots/assets; editor timeline; shot actions; preview/master render and job/task status; cancel | Owner scoping and timeline revision/reference checks exist. Paging exists; no project DELETE/archive route. Full timeline control/schema/renderer map unfinished. |
| Director/planning | `actions/director.ts`: plan, start/get/retry planning job, approve, generate | POST plan/plan-jobs/retry/approve-plan/generate; GET plan-job; production estimate | Planning job has queued/running/succeeded/failed and error/attempt fields; no per-scene percentage. |
| Productions | `actions/productions.ts`: list/get/DAG/budget/attempts/cancel/resume | project productions; production detail/plan/validate/approve/start/resume/cancel/budget/tasks/DAG/attempts | Source has owner lookup; resume preserves completed scenes and re-estimates added credits. Runtime state transitions not verified. |
| Stock media | `actions/media.ts`: provider/search/import | GET `/media/providers`; POST `/media/search`, `/import-stock` | Provider calls and licensing/availability remain external/unverified. Not device-file ingest. |
| Exports | `actions/exports.ts`: list/create | GET/POST `/projects/{id}/exports` | Route nesting matches exactly. Requires project ownership and ready master; supports limited aspect-ratio variants. |
| Account/usage | `actions/usage.ts`; account page/export | GET `/account/usage`, `/entitlements`, `/export` | Aggregated account usage is not the design’s live per-model telemetry. No account deletion route identified. |
| Workflows | `actions/workflows.ts`: ads, product, YouTube, URL preview/create, podcast, presentation, shorts, repurpose, dubbing | POST `/workflows/*` | Action families connect in source. Each body, validation and UI terminal/error state was not individually traced. |
| Auth/Polar | Better Auth UI and `frontend/src/lib/auth.ts` | Better Auth routes, Polar portal/checkout and `onOrderPaid` relay to `/credits/purchase` | Relay uses Next-to-FastAPI signed identity; backend allowlists product IDs and de-dupes order reference. Production secret/config/callback behavior unverified. |

### Actual controls and mockup controls

The 526 regex matches include buttons, links, forms, handlers, selects and tabs, with repeated shared components; it cannot be counted as unique controls. All 12 action modules were enumerated and compared at function-family level. The Stitch controls were visually reviewed. **A component-by-component manual ledger of every one of the 526 matches—including each menu, keyboard affordance, dialog validation and responsive handler—was not completed.** Do not treat this as exhaustive control verification.

- Generation forms have server actions and routes for supported modes. Backend validates model/capabilities, moderation, media duration, entitlements, concurrency and reserves credits. UI sends no idempotency key; each form’s exact field/error presentation was not individually compared. The failed-screen “retry with tuned parameters” is not a user generation-retry API; production resume and planner retry are distinct.
- Upload buttons use presign then browser PUT. Project asset registration checks user prefix, kind/content, size and audio duration (`projects.py:797-954`). Actual S3 object completion/ACL/content is unverified. Camera/multi-drop/chunk repair/background upload controls have no matching V2 handler.
- Generation detail can read status and request cancellation. Cancellation is a request, not an immediate refund; provider completion may remain authoritative. No source contract supplies Stitch’s exact progress/ETA/GPU/VRAM/FPS/logs/seed/iteration telemetry.
- Project controls include create/update/list/detail, plan/approve/generate, shot submit/regenerate/version select, editor save, render and preview. No project delete/archive API. Search/filter/status controls need individual UI-to-query review; API list query is only limit/offset.
- Editor save checks owned references, shared prompt consistency and base revision under a project row lock (`projects.py:424-515`). This does not prove support for all Stitch track locks, transitions, color/LUT, 60fps, 5.1 audio, arbitrary trims/hotkeys or render QA; full field mapping remains open.
- Brand kit edit/default/duplicate is not fully exposed in actions. Credit design claims (auto-refill, invoice/tax, bonus, Apple Pay/accounting sync) lack matching V2 actions. Admin endpoints are narrowly privileged operations, not team invitations/seats/SSO/IP/security policy UI.
- Global navigation/routes and shared component controls were inventoried, but every keyboard/focus, menu, mobile breakpoint, dialog validation and state transition was not manually mapped. No runtime accessibility/browser checks were done.

## 5. API coverage inventory and contract comparison

92 route declarations were found in 16 router modules: health/metrics; admin; account; brand kits; credits; generations; exports; media; models; projects; productions; uploads; webhooks; workflows. Product families include account entitlements/usage/export; admin credit adjustments, flagged/user generations, entitlement patch and operations summary; generation estimates and seven create types plus list/detail/rename/cancel; model catalog; project planning/plan-jobs, assets, editor timeline, shot versions and render/preview; production budget/DAG/tasks/attempts; credit packs/balance/transactions/purchase; brand-kit CRUD; exports; media; upload; inbound Fal/Modal callbacks; nine workflow types.

Authentication source: `frontend/src/lib/backend.ts:12-23,50-62` signs `(user_id,timestamp,role)` with HMAC and forwards user identity; `backend/app/core/security.py:42-62` checks timestamp/role/signature. `dependencies.py:24-70` installs request identity/rate limit/RLS context; project/production code checks ownership; admin endpoints use role gates. These are source facts, not deployment or negative-access test evidence.

Contract findings:

- `GenerationResponse` (`backend/app/schemas/generation.py:148-168`) exposes status, type/model, dimensions/duration, reserved/charged credits, estimate/actual cost, retry/errors/output/timestamps. It does not include live percent, ETA, GPU hardware, seed, frame logs or node metrics shown in designs.
- Generation list accepts limit 1–100 and offset ≥0 and returns `has_more` (`routers/generations.py:128-136`); no search/status/type/favorite/sort API.
- Brand kit GET-one/PATCH exists, but frontend action module only list/create/delete: backend capability lacks a matching current frontend action.
- Export action paths match router prefix (`frontend/src/actions/exports.ts:35-48`; `backend/app/routers/exports.py:13-29`). Earlier mismatch suspicion is contradicted.
- `/account/usage` is aggregate usage, not live provider compute telemetry. No CSV report, threshold mutation, per-provider invoice/COGS, customer webhook or user API-key route was found.
- Team membership/seats, outgoing webhook management, custom DNS/domain, auto-refill, tax/invoice sync, camera/multipart ingestion and provider reconciliation screens lack corresponding API surface in the reviewed V2 routes/services. These are missing from the current source scope, not failed runtime endpoints.

## 6. End-to-end workflow and worker safety

### Generation → provider → finalization

**Trace:** `/create/*` action → `backendFetch` HMAC → `/api/v1/generations/...` (`routers/generations.py:28-113`) → verified-email/current-user/DB context → `GenerationService.create` validation, quote/approval/model/settings snapshots → generation row + `CreditService.reserve` in transaction A → queued-state commit → ARQ `submit_generation` enqueue (`services/generation/service.py:248-495`; `jobs/queue.py:85-100`). Worker reloads row under lock, validates approved model/cost snapshot and status, writes a short-lived claim, commits before provider call; second worker observes live claim (`service.py:498-548`; `submission_claim.py:1-81`). It pins provider/model/endpoint on retry. A possibly accepted provider call with lost response is marked unknown and credits remain held (`service.py:650-693`).

Provider callback route verifies Fal Ed25519/JWKS or Modal HMAC signature and timestamp (`routers/webhooks.py:17-42`, provider verifier files), records unique `WebhookEvent`, ignores processed/terminal duplicates, maps cancellation/error/success, marks POSTPROCESSING and enqueues finalization (`app/webhooks/fal.py:26-152`, `modal.py:35-112`). Finalizer downloads/probes/stores output privately, reconciles actual charge/refund and commits completed status with refund together (`jobs/generation.py:43-199`).

**Guarantees and limits:** service checks an optional user idempotency key and catches the unique-index race (`service.py:263-276,454-477`; model `generation.py:28-30`). Since UI actions omit the key, normal repeated submits are not protected. Queue duplicate instrumentation is observational; queue IDs alone are not exactly-once. DB row lock + persisted lease reduces concurrent duplicate provider submission. A crash after provider accepts but before provider request ID is saved remains inherently ambiguous; system chooses hold/no unsafe retry. The sweep re-enqueues known queued/postprocessing work and polls known Fal IDs, but marks ambiguous cases for reconciliation (`scheduler/tasks.py:52-123`). No resolution API/operator UI was found.

### Credits, purchase, cancellation

`CreditService.reserve` locks balance, writes ledger; refund uses stable references and unique constraints (`services/credits/service.py:28-110`). Purchase relay maps only configured Polar product IDs and uses unique order external reference `polar-order:{order_id}` (`routers/credits.py:37-64`; frontend callback `lib/auth.ts:149-199`). Generation finalization charges no more than reserved; under-reservation difference is recorded, and completed state/refund share a transaction (`jobs/generation.py:106-178`). Cancellation records a request; it refunds only when provider confirms cancellation or worker proves it was never submitted (`GenerationService.cancel`, confirm, settle: `service.py:849-977`). These controls are **IMPLEMENTED, NOT VERIFIED** under database concurrency or live Polar/provider callbacks.

### Project/plan/production/render/export

Projects support create/list/detail/update, characters/shots, assets and timeline. Planning runs direct or as a durable planning job with queued/running/succeeded/failed state and retry. User reviews/edits and approves, then `POST /projects/{id}/generate` reserves budget and starts ready DAG tasks. Production APIs expose plan validation, budget, DAG/tasks/attempts, cancel and resume; resume checks retry budget and preserves completed scene outputs (`routers/productions.py:164-294`). Runtime DAG order and concurrency are unverified.

Editor save uses project row lock, revision conflict check, owned shot/assets validation and persists timeline (`projects.py:424-515`). Master render and preview are separate: preview does not reserve credits or replace master pointer; editor render requires completed clips and enqueues render task (`projects.py:1043-1237`). Status endpoints expose persisted task/progress fields, but not Stitch’s live hardware telemetry. Export service requires owned project in READY state and output master; creates aspect variant/export record and performs media work in request service path (`services/export/service.py:36-133`). No registered export worker, detailed progress, metadata package or invoice bundle was found.

### Upload/storage

`POST /uploads/presign` requires verified user and allowed MIME/prefix configuration (`routers/uploads.py:21-52`); browser uploads directly to S3. Project asset registration then validates own upload prefix, kind/MIME/size and probes audio duration (`routers/projects.py:797-954`). Project/media/library reads can issue private signed downloads. Bucket policy, object ACL, URL expiry, orphan cleanup, actual content sniffing and deletion lifecycle were not verified. No camera ingest, batch state machine, multipart chunk repair, offline buffer, embedding/LoRA pipeline or auto timeline append API/worker exists in the reviewed paths.

### Worker and recovery inventory

`backend/app/workers/worker.py:12-44` registers generation submit/finalize, production scene/voice/captions/music/branding/render, preview render and planning jobs; ARQ max jobs=10 and job timeout is max(300, movie assembly limit). `jobs/queue.py` enqueues normal generation with ID and expiry; preview/planning derive job IDs, while duplicate enqueue metrics do not prevent duplicate queue attempts. `scheduler/tasks.py:sweep_stuck_generations` re-enqueues finalize, reclaims stale claims, re-enqueues known queued work and polls Fal status; ambiguous outcomes remain held for reconciliation. Scheduler registration cadence/leadership and production worker restart recovery were not runtime-established.

| Workflow | Source states/recovery | Open verification |
|---|---|---|
| Generation | reserving, queued, processing, postprocessing, complete, failed/refunded, cancellation requested/cancelled; retries/attempts and sweeper | duplicate UI submit, concurrent workers, unknown outcome resolution, callback order and crash recovery need isolated DB/Redis tests. |
| Credits | reservation, charge, refund/reconciliation ledger; purchase/refund dedupe references | indexes and transaction race behavior need DB verification; do not promise exact-once until focused tests pass. |
| Planning | queued/running/succeeded/failed; attempt/error and failed-job retry | polling and worker crash/lease recovery not runtime tested; no scene percent. |
| Production | planned/approved/queued/running/failed/cancelled/completed; DAG/budget/resume | concurrent resume/cancel and real credit settlement need DB/worker verification. |
| Render | queued/running/progress/success/failure; preview separate from master | design alerts/logs/hardware events not established; cancellation refund policy differs by workflow. |
| Export | processing/completed/failed; variant reuse | inline rendering, timeouts, repeated request and UI recovery need review. |
| Upload | presign → direct PUT → project asset registration | completion/abandonment, real bucket privacy and cleanup remain unverified. |
| Auth/purchase | Better Auth verification/reset; Polar paid callback relay | production SES/POLAR delivery and secret/config mapping unverified; account deletion not found. |

## 7. Prioritized risk register

| Priority | Status | Finding | Evidence and impact | Next step |
|---|---|---|---|---|
| P0 | **CONFIRMED SOURCE GAP** | UI generation POSTs omit an idempotency key | `frontend/src/actions/generation.ts:70-310`; route supports optional key; DB unique index exists in `0001_generation_platform.py:178`; duplicate user submits can make separate jobs/reservations | Design key lifecycle per intentional submit; verify same-key retries and double click in isolated DB before paid generation. |
| P0 | **RISK / BLOCKED** | Ambiguous provider outcomes can hold reserved credits without a found resolution UI | `GenerationService._mark_submission_outcome_unknown:650-693`; sweep leaves reconciliation-required cases in `scheduler/tasks.py:90-103` | Define audited operator resolution using provider evidence; never auto-refund/retry while acceptance is unknown. |
| P0 | **IMPLEMENTED, NOT VERIFIED** | Credit settlement/refund, purchase grant and cancellation depend on DB concurrency/constraints | `services/credits/service.py`; generation finalizer; purchase callback; recovered race/callback tests exist but were not run | Verify DB target and run focused tests only on isolated approved DB/Redis. |
| P1 | **MISSING** | Generation screen telemetry (real progress %, ETA, GPU/VRAM/FPS/loss/logs) | Generation response schema has no such fields; Stitch shows precise live-looking values | Show persisted states only or define provider-backed event contract before UI claims. |
| P1 | **MISSING** | Team, seats, SSO/IP controls, API-key CRUD, customer outgoing webhooks | No matching frontend routes/actions or backend API/service in reviewed inventory | Decide scope; remove or mark mock controls before implementation work. |
| P1 | **MISSING** | Provider invoice/margin dashboard, billing invoices/tax/auto-refill/subscriptions | Credits and usage APIs are narrower; no matching customer cost-reconcile or invoice endpoints | Treat financial figures in Stitch as sample data; never present as real reconciled cost. |
| P1 | **MISSING** | Mobile camera/batch/multipart ingest, offline buffer and vault workflow | General presign and project asset registration are not a camera pipeline | Product decision; design upload completion, ownership and cleanup before feature work. |
| P1 | **PARTIAL** | Search, filters, favorites, sorting and richer empty states in libraries | List APIs have pagination but no corresponding search/filter contract | Trace actual UI controls individually and align with server query behavior. |
| P1 | **PARTIAL** | Brand-kit editor | Backend GET/PATCH exists; frontend actions only list/create/delete | Map supported fields then expose edit/save only where backend contract supports it. |
| P1 | **RISK IDENTIFIED** | Export rendering runs through service request path | `services/export/service.py:41-100`; no registered export worker found | Review timeouts/idempotent concurrent calls; move to existing ARQ only if needed and approved. |
| P1 | **MISSING** | Project delete/archive and account delete/retention flow | No matching route/action located | Confirm retention product requirements; design owner-safe deletion lifecycle. |
| P1 | **BLOCKED** | Real S3 privacy, signed URL expiry, orphan cleanup and deletion | Source has presign/allowlist/ownership paths; AWS was not contacted | Review non-secret config and verify only in isolated private bucket after approval. |
| P2 | **PARTIAL / BLOCKED** | Stitch editor tracks, transitions, color/LUT, 60 fps, 5.1, export QC controls | Timeline save and renderer exist, full control/schema/render mapping unfinished | Produce a control-to-field/render operation checklist before implementation. |
| P2 | **BLOCKED** | SES, Polar, Fal, Modal production configuration and callbacks | Code exists; no external account/provider used | Verify sandbox delivery/signatures/product mapping only after explicit authorization. |
| P2 | **CONFIRMED RETIRED** | Next `/api/fal` and `/api/inngest` are compatibility endpoints | `frontend/src/app/api/fal/route.ts` returns 410 (Fal handled by FastAPI); `api/inngest/route.ts` GET/POST return 410 (generation queue moved to Fal) | Keep these retired routes documented; no duplicate active queue/callback path was found. |

No exploitable cross-user vulnerability was confirmed by static review. Owner checks, HMAC auth, rate limits and RLS context are present in code, but negative cross-user access, deployed RLS state, callback replay/forgery and S3 access remain unverified.

## 8. Backend, migrations and tests

The reviewed backend contains 16 router modules, 92 route declarations and service/model families for generation/attempts, credits, project/shot/version/asset/brand kit, production plans/budgets/tasks/dependencies, render/export/content variants, webhook events, storage/media, provider integrations and health/operations. Architecture boundary is FastAPI/PostgreSQL `core`; Next/Prisma owns auth in `auth` (per `AGENTS.md` and roadmap).

Alembic files `0001`–`0019` are present; `0015`–`0019` are untracked in the recorded baseline. `0001_generation_platform.py:178` creates the unique `(user_id,idempotency_key)` index. Prior roadmap DB evidence is local and stops at 0018; no DB was queried here. Applied revision, actual constraints, RLS and Prisma status are **BLOCKED / unknown**. No migration was run.

72 test/spec files were inventoried, including recovered credit race/refund/callback, fake generation safety, RLS, submission claim/worker recovery; editor phases, ownership, planning, provider cancellation/webhooks, rate limiting, storage cleanup, render state and auth tests. Names demonstrate intent only; zero were run. Historical counts in older audits are not evidence for this current dirty tree.

## 9. Evidence boundaries and verification plan

### Completed read-only checks

- Recorded Git branch/HEAD/dirty state without mutation.
- Read previous audit, roadmap and current AGENTS instructions.
- Counted and reviewed all 54 Stitch HTML files and paired PNGs; inspected four extra PNG references.
- Inventoried 27 frontend pages, four route handlers, 12 server-action modules, 16 FastAPI routers/92 route declarations and the test/migration files.
- Traced source for generation/idempotency/credits/provider claim and callbacks/finalization/cancel/reconciliation; planning/production/editor/render/export; upload/asset registration; auth/purchase/HMAC ownership boundary.
- Created this new report only; existing audit and application files remain unchanged.

### Explicitly blocked or incomplete

- No tests, typecheck/build, browser, screen-reader or keyboard check was run.
- No API/service/worker/Docker/Redis/database was started or contacted; no DB migration/constraint/RLS state can be stated.
- No Fal, Modal, Polar, SES or AWS/S3 external requests or writes; signatures, order grants, provider costs, S3 ACL/TTL/content and lifecycle unverified.
- The 526 raw frontend interaction matches were not individually hand-mapped. Every menu/dialog/form field, keyboard interaction and responsive state is not accounted for yet.
- Each workflow form’s exact payload/validation/error rendering, all 15 `/workflows/*` flows, every library filter, full editor field/render mapping and all loading/empty/success/failure UI states were not traced end-to-end.
- `invoiai-enterpise-work` was not found in the earlier read-only search. A current direct Documents directory check finds `C:\Users\SAMSUNG\Documents\invoiai`, V1 `vivid-gen`, V2 and a backup folder, but no exact named destination. No design files were copied; do not assume `invoiai` is the intended destination.
- This report is therefore a detailed checkpoint and explicitly not an exhaustive audit.

### Smallest safe follow-up order

1. Confirm intended source baseline with repository owner; review untracked changes/migrations without altering them and positively identify any DB before querying it.
2. In an isolated, named DB/Redis only, test same-key concurrency, duplicate UI submits, reserve/refund atomicity, callbacks out of order, unknown provider outcome, cancel/complete race, worker crash/lease, queue outage and production resume. Never point isolated tests at the normal 5432 DB.
3. After authorization, run focused V2 tests with fake provider only; then typecheck/build/browser and accessibility checks.
4. Verify media and download behavior only against a private isolated bucket with explicit AWS authorization; no production bucket writes.
5. Verify Polar/Fal/Modal/SES sandbox callback, signature and product mapping only with explicit external sandbox authorization.
6. Complete a manual component-level control matrix and map every workflow/design affordance to actual handler, request, response and terminal UI; revise unsupported designs before planning implementation.

## 10. Recommended implementation order after audit sign-off

1. Decide generation submit idempotency semantics and add a supported operator resolution path for unknown provider outcomes.
2. Prove credits, provider callback dedupe, cancellation and worker recovery before paid provider enablement.
3. Align generation cost/status/error/retry UI with actual response contract; remove fake progress/hardware claims.
4. Complete libraries’ search/filter/empty/error handling and brand-kit editing only for supported fields.
5. Decide whether to scope down or plan design-only enterprise surfaces (teams, API keys/outgoing webhooks, costs/usage, invoices, mobile ingest/vault/settings). Keep irreversible transfer/purge and cross-account KMS claims out until designed and secured.
6. Verify uploads/private downloads/cleanup/retention and project/export recovery.
7. Reconcile migrations and regression results against a positively identified V2 DB after backup and authorization.

## 11. Completion checklist

| Scope | Count / status |
|---|---|
| Stitch HTML screens | 54/54 enumerated/read; 54/54 paired images visually inspected. |
| Extra screenshots | 4/4 inspected/classified as unrelated or alternate references. |
| Stitch artifacts | 116 export files + one companion ZIP = 117; full hashes below; no copies made. |
| Frontend routes | 27 pages + four route handlers inventoried. |
| Frontend actions | 12/12 modules/function families inventoried and compared to route families. |
| Backend APIs | 92/92 route declarations inventoried by router/family; critical contracts inspected. |
| Frontend controls | 526 raw pattern matches; not unique; individual mapping incomplete. |
| Tests | 72 test/spec files inventoried; 0 run. |
| Critical workflows | Source-level trace completed for generation/credits/callbacks/workers; project planning/production/editor/render/export; uploads; auth/purchase. Runtime blocked. |
| Database | 19 migration files present; applied state unknown; no DB access. |
| Audit completion | Detailed report saved, but not exhaustive. Outstanding screen/control/workflow items are listed above. |

## 11.1 Stitch design notes and project-reference reconciliation

The export’s three `DESIGN.md` files and `project_master_reference.md` were reviewed. The style notes define three visual systems (Obsidian Kinetic, Obsidian Ledger and VividGen Studio Engine), with differing accent colors, typography, spacing and desktop/mobile behavior. The VividGen engine notes describe content-first creation and a mobile bottom action/sheet; Ledger specifies operational tables and an audit drawer. These are design directions, not implementation evidence. Some notes recommend removing or suppressing focus rings; that conflicts with accessible keyboard focus expectations and must not be copied without an accessibility review. The V2 roadmap remains the authority for honest progress and cost language.

The master reference is explicitly a repository snapshot dated 2026-11-25 and warns source presence does not prove production behavior (`project_master_reference.md:15-34,485-495,584-595`). Current-source cross-checks:

- It correctly identifies `/api/fal` and `/api/inngest` as retired 410 responses (`project_master_reference.md:357-359`; verified in both current route files).
- It describes `/create` and `/create/text-to-video` as different but overlapping project/storyboard creation forms. Current `/create` mounts `DirectorPromptForm` (`frontend/src/app/(main)/create/page.tsx:19,58`); `/create/text-to-video` mounts `TextToVideoForm` (`.../text-to-video/page.tsx:2,12`). The latter creates a project, queues a planning job and routes to the project for plan review; it does **not** call standalone POST `/generations/text-to-video` (`components/create/text-to-video-form.tsx:25-50`). Thus Stitch screen 53’s single-clip generate/estimate/seed/camera rig UI is a **behavior mismatch** with the current route, despite the similar route name. The separate direct-generation actions/routes exist, but their page must be checked for exact mapping.
- The old reference calls `ClientHome` orphaned. Search of current `frontend/src` finds only its declaration, with no importer; its modal subtree is not reachable from the inspected route graph (`components/client-home.tsx:11-18,49`).
- The old note that the reachable photo-to-video modal sends 1080p is stale for the current caller: `photo-to-video-modal.tsx:79` fixes requested resolution to `"720"`. The action has a latent branch mapping input string `"1080"` to `"1080p"`, while backend request schema accepts only `420p`/`720p` (`actions/generation.ts:83-87`; `schemas/generation.py:38-45`). Since no current route importer of the modal was found, classify this as a legacy/unreachable latent contract hazard, not a confirmed live route defect.
- The landing page currently makes business claims for shared team brand kits, pooled credit balances and developer API/webhooks (`frontend/src/app/(landing)/page.tsx:111,115`). Current data/API inventory does not support team pooling, a public API-key surface or configurable outgoing hooks. This is a confirmed mismatch between current marketing copy and found product capabilities, although public-page production status/content was not runtime checked.
## 12. SHA-256 source artifact manifest (no files copied)

The following manifest covers all files currently present in the Stitch export directory and its companion ZIP. It supports later duplicate-safe comparison; it is not permission to copy. Recompute hashes if source artifacts change.

| SHA-256 | Relative path |
|---|---|
| `33a193fc74d5e39aeecd0f2fd6731939fb7a566e8c240ab679beb251fbf35060` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign.zip` |
| `5eb2b44f1cf304cbfd6d0e4857854cda00a5d23451adc8fa2bb3866d8939ed12` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/brand_kit_editor_modal/code.html` |
| `88def90055affe33cf6dd089bc450873bc9726e1854f95099979671bad8ca222` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/brand_kit_editor_modal/screen.png` |
| `b40aadce45e5c18f9aa1184c0ff3ef55e79b0373c44fcac6f6fc5431c34d1d32` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/create_studio/code.html` |
| `49ac7040c37a6a8f1fcf825157f6983f9bed77e90192f9a27924fd0c244edac8` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/create_studio/screen.png` |
| `d0d5b37fa9e285e9397efb5024b0252fc8b562d2eb751ca07fc3da38f85cc444` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/credit_packs_invoicing/code.html` |
| `15353b54277e49920e9b1d71e28c4a53bf1f443dd6462ad412766eadae8ddf25` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/credit_packs_invoicing/screen.png` |
| `f29d7808224e2c141180fd80319b36a096574e38af787681e5ec75da5987add0` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/credits_billing_minimalist/code.html` |
| `4b37479f35404d817add022ad8c8e79475e7f6a4d59f14198357d645ce99fe2a` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/credits_billing_minimalist/screen.png` |
| `5ec53c4d2cf68c81f8dbbe91f6f8e58917331daf95fe9a3a9e7b013892a4de23` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/credits_ledger_settlement/code.html` |
| `faca0882df8d5d581286a1e01139afa12fa016688348cab1a4d510718c9d3a82` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/credits_ledger_settlement/screen.png` |
| `c3a45671939ef7f1b39694a64c58caa50b9a2748fbedeabc5956761586695b0c` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/generation_detail_view_failed_recovery_state/code.html` |
| `0bfbf1a80569e61015abfbff145d8bef59f1179d6eb104a6f9eb91479d6ecb1e` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/generation_detail_view_failed_recovery_state/screen.png` |
| `15269696a8d355608ff2243af7960dc4d78d0666418150354f996e87ae33d9df` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/generation_detail_view_generations_id/code.html` |
| `7bb134add661de760ec151992e64c3f111f5d334cd55328fbbf0b959e221b2fb` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/generation_detail_view_generations_id/screen.png` |
| `e9d395313cf52b02495c7bbbb3199c30d47a1f1fa5a62ac94a3c8d8fb5157eff` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/generation_detail_view_in_flight_processing_state/code.html` |
| `37744cf58e4db4b48a4a63fb1e6c46ed01b67559bb28ce6ab5dc40710e95b372` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/generation_detail_view_in_flight_processing_state/screen.png` |
| `05a07372e1e9764c63bcffa34b5228f2c8a6757d40a91effcb92c348a47d818b` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/generations_library/code.html` |
| `06c0ca0338881fbedf7315f4e4425c1fb021ac3988cdbd9eb2a0492d62f59f2a` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/generations_library/screen.png` |
| `08b4b450b91a1a3f052b699122d58790d6a3e94ea5a6fa20f822a27556de6a21` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/invite_member_modal_drawer/code.html` |
| `7cacc98133117837676ae77840989d818898bae134d877f8b5262c9b8da6aaf6` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/invite_member_modal_drawer/screen.png` |
| `88dca31a857bc34bdfa15d25e8f910b214b7ef889117641ccca78a1c9aec0b46` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/invite_member_modal_seat_limit_reached_state/code.html` |
| `bbff0300137e290e567643ea4675841ed703af2199098073b18c1e6f2f993045` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/invite_member_modal_seat_limit_reached_state/screen.png` |
| `fc3cdfc5684d61a4d987c7d6b17e8d5a1034dcbb55e18b5d8849862a36cf854a` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/invite_member_modal_validation_error_state/code.html` |
| `91ae5819bf5ec7cbcddf417c7626587ed42a784e91842deb22a2b6df63673f28` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/invite_member_modal_validation_error_state/screen.png` |
| `1baad71558d17b2b84744fd7094f139527c1011995b50eb5cb1146b17f40b837` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/mobile_account_credits_top_up/code.html` |
| `cdf3bde291b62039bfc039b0d15b7e48efeed653fa997494d3e0c48f615f5996` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/mobile_account_credits_top_up/screen.png` |
| `0571b213f2efd3cad69972f4661a49f45b1b7e6f9afa942aa6ee10a13567e537` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/mobile_asset_vault/code.html` |
| `88edce7b3e3c38b665fabfd0e9469807280108b2355ff5cdd3632e345f9eec9b` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/mobile_asset_vault/screen.png` |
| `d9b5e177f055236b8052b582ecd44501da2f4a1b65ae49e662ddf0d39e18cf43` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/mobile_batch_multi_take_ingest_queue/code.html` |
| `a320079aaa7a2447f223e0bbc02d23b07dee6487ff3c5f884d364fbdffa78eba` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/mobile_batch_multi_take_ingest_queue/screen.png` |
| `329209779740aff84c1f81b4a6de82481ec16e972ea877e194e0f95daf74aba7` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/mobile_camera_ingest_active_recording_state/code.html` |
| `32052ba66a002549ff66ba2c3860d140240692d5cd76b336a2b3dda562176f96` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/mobile_camera_ingest_active_recording_state/screen.png` |
| `870512939af994ad2f030ec9667efa190acc31fcd5618563239213166073d460` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/mobile_camera_ingest_network_drop_local_buffer_state/code.html` |
| `802e49d8ebf6199a648d14d4ba5896d19614ab0ab394addd06db08f00cb95b6d` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/mobile_camera_ingest_network_drop_local_buffer_state/screen.png` |
| `dee02c7f791d66c9ec128292fe78d86189f5a556620b9fa543a622b1e726f9e9` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/mobile_camera_ingest_paused_hold_state/code.html` |
| `2210289bf2724903b46f071e70e0ceb067833f6ad15150923c606ad5e0664716` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/mobile_camera_ingest_paused_hold_state/screen.png` |
| `cc5638050ff51d8b79754ea413ecdc742c692fd78efe7d1cd68c6518688777ee` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/mobile_camera_video_ingest_sheet/code.html` |
| `3eb0630cb6b2a7dfb72002b0a19aa422d30a047b92eb31ca6f76aa3d1582646d` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/mobile_camera_video_ingest_sheet/screen.png` |
| `86b3c2f0f30da4602f1f7bbc171a79022017bf5f58ae99899fb36465477ab751` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/mobile_ingest_all_pipeline_stages_ready/code.html` |
| `8d926fd3e449b0718ab3307324c8438ef0a667b16fd40cb5ef99dda11d4f28ee` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/mobile_ingest_all_pipeline_stages_ready/screen.png` |
| `0828a2ab2052c39dcff3ceff50e825a3a0ec0e56422e16bd9d8874239819ab40` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/mobile_ingest_completed_processing/code.html` |
| `abc74c64a4fae42add426959540787a86fe485bddb5e0b3c85a693de1f8a06a2` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/mobile_ingest_completed_processing/screen.png` |
| `b6cd617852604dea7238668eb30f4d799ead113e287c9d97307da6863331399d` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/mobile_ingest_device_files_batch_staging/code.html` |
| `a38a1954d28878089d704d80113d06d43e450f30b3c81b5920b165a44ed14eed` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/mobile_ingest_device_files_batch_staging/screen.png` |
| `57505ecd97227cd41120c3e7de6f801af87c2f0b2c1d313ea52ea362b4717f15` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/mobile_ingest_pipeline_failure_resync_state/code.html` |
| `de1010610b95e15e6fd510b11fdae2bd2bd9edd5fd8836431f8574b48a70a1a4` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/mobile_ingest_pipeline_failure_resync_state/screen.png` |
| `1efe3182fe22463bddd040a96762132d8c43421dd152fbb54d7c9ec59891daa6` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/mobile_ingest_upload_transfer_progress/code.html` |
| `16c746290c150e6a16cd386dfcc9b048c10e186180cff8449053635547620049` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/mobile_ingest_upload_transfer_progress/screen.png` |
| `287523a62ba46f88446c7bdf134db001894744907695603d997a5bb17279617c` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/mobile_projects_library/code.html` |
| `d8879c0dbb61a14cadacf9ec429829a67d252821f591235da47c0a98ce60d49a` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/mobile_projects_library/screen.png` |
| `c5bddf0f93f7dcf86dcfbf515f0c4ff2d9f37fd16d3817cae27c7faf5d82338a` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/mobile_projects_vault_empty_states/code.html` |
| `0786d78381227ffd3dea45d34fb72d9d82bdaa32064f6e625d70cf7135df30c6` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/mobile_projects_vault_empty_states/screen.png` |
| `f12580f60b7d8c0fc86c6f7a21c715ddf21defade152adab5b6ad5368a7207dc` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/mobile_shot_detail_version_picker/code.html` |
| `5361b808ae948c99b7af7ec11711bf997504b06d330f166cce870dde272eb024` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/mobile_shot_detail_version_picker/screen.png` |
| `f0129733178eda81fb67c96e105f9c9864b6fa7dec8af3cc27ff6749ba4fc556` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/mobile_studio_quick_create/code.html` |
| `cb03ed84de318e9c728d1accc17584dee9a843ec44d899a507cf9a8c16221282` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/mobile_studio_quick_create/screen.png` |
| `e38e62d92d2b4bcc705ee898b81d2bb2f0831739f760bba4ce08882c6306641f` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/multi_track_video_timeline_empty_assembly_state/code.html` |
| `48b5f43f057100b49f3a9c5007ae164d46f4f4dd88ec2ade092413158cff03ff` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/multi_track_video_timeline_empty_assembly_state/screen.png` |
| `351db7178f3c6f467051b7636d8efedc0a84a7e629490c2a3427eff3b91769fe` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/multi_track_video_timeline_master_render_processing_state/code.html` |
| `28ef7250c6f85dab14406f63449625938584fd2e1c581cbb756f4279b90d7fc4` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/multi_track_video_timeline_master_render_processing_state/screen.png` |
| `801354962d735ba94f25ba1042d760f0ddab5b52a8457b1845d24c9b6a355d03` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/multi_track_video_timeline_sequence_editor/code.html` |
| `4e84fe0e4335f8a94b41a86aeb59ec95ac777acf988f1614e31c2063e32c82d0` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/multi_track_video_timeline_sequence_editor/screen.png` |
| `b1356edc7c226e29343714d49293ac0e68c57ddde1542d16a5ae9215eb03512e` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/obsidian_kinetic/DESIGN.md` |
| `ff3157c8224880212e3a9727f602f419ebd88c8fe4e504b574a219f59876d93f` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/obsidian_ledger/DESIGN.md` |
| `aa0a7310b25bf57d102754f440cbb8580719dd852889ef2676ea6828278a0ce7` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/project_master_reference.md` |
| `24c9966dc72dd3379a462c9221ecba8f25d798f56e4319808e7b36ff79f53106` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/project_storyboard_ai_director/code.html` |
| `1579376dade6dffa8bee6ee7019295d438f2f715649ab473be5c48e526043607` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/project_storyboard_ai_director/screen.png` |
| `c0067616f7b28d33ad09cf60c4de1d92b8949f8b57aa8a636a7afef39513479c` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/project_storyboard_empty_ai_director_brief_state/code.html` |
| `f63175c3b0f4083c522dee9e89f7671be0ed55ffdd5cbf7cd5a92c46c8ddef8f` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/project_storyboard_empty_ai_director_brief_state/screen.png` |
| `154e80715baca2df81e8501e14a592524741349f5decad4f03b942b826383f2d` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/project_storyboard_master_cut_export_modal_state/code.html` |
| `ad7cf677ac784e5cfd3327b05f64821e8c69209cb024144bdd641f553e7856f4` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/project_storyboard_master_cut_export_modal_state/screen.png` |
| `6014ae5b61e6cc89dd9a17ba174f96a68d32554efe53e0db6a02f033cc215195` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/projects_library_1/code.html` |
| `fbdf19acf68f639cf532c81e7834e34e0e219ca7fde91adb1efa0e9d4aed1dbd` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/projects_library_1/screen.png` |
| `1366299d744a8a374647c8364aaac60872cc98dc825f216c6bd84297eb30551f` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/projects_library_2/code.html` |
| `a171a4d35ce512e0d623b38995528eaf6645ce1261102a9135ad8d695dadfcb1` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/projects_library_2/screen.png` |
| `b08137e08ac16249e03acbaeece883ce7911cd2be3940043f47412868fa7471a` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/projects_library_no_search_results_state/code.html` |
| `400a130f6693c150c79bc58ed10bea0c0de4d3f1a8f400fb8e5d08ce25bb72e1` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/projects_library_no_search_results_state/screen.png` |
| `32db735b2dc930358ff4a8ab69b73c825476cd68ae24cfaddf2c13db072233fc` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/provider_cost_reconciliation/code.html` |
| `ffc5125b86acbedbe2af7011c0b5c491f91572bbea86c41300a1a7e1382a6291` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/provider_cost_reconciliation/screen.png` |
| `a3b6955c3180341fdd83824f52e9d55b48d21dfc64ccf7501634c1d705408bc1` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/render_monitoring_minimal_mobile/code.html` |
| `56c66f12cc730823875f7add4db808332c5073262d8fcd153d5c190fa84e93d4` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/render_monitoring_minimal_mobile/screen.png` |
| `37ebaa05f5c0180bf57b24cc53649b8deb3ee0e02ac99d113153af08d33e23b6` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/render_monitoring_mobile/code.html` |
| `62e33feb16e65d73ae132ef72f97b21698e48a0e0439021a8a381316725d590f` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/render_monitoring_mobile/screen.png` |
| `a242549d5632418ddfb72cef563b4dfdb13169f3842e4b9cc03cf19be82641cb` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/screenshot_15.png/screen.png` |
| `ec00a91bb0f2217ce5bbdb9d75ed23f72845907e1a3af1ae9c0bf691877ddc1c` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/screenshot_18.png/screen.png` |
| `0f4a1ebec0a1a1c963e241ff138689c12b376802c8f0d4cdd61dd54fbceeb1e3` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/screenshot_275.png/screen.png` |
| `12d0a836a67be9c272ca7f2fa3b0c3531bda7487865599760ab5b86a9f033502` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/screenshot_276.png/screen.png` |
| `a84f20976131f99a3ae364f858a5c9cf56c7998f437789905841dd78d80a69ea` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/studio_dashboard_empty_state/code.html` |
| `2448b5a6f53292b793bbcba2047a30cbfc82dd4216b6280de9e5c8f15f7fa39b` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/studio_dashboard_empty_state/screen.png` |
| `08765c85224b62d0377c5fdace4a95c9488000f64dddfb7978196b98efea0c3a` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/studio_dashboard_generating_state/code.html` |
| `df84a15811bd9585d8d9a8292e11668d0b571f44f10627d4385688f9d60d98ab` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/studio_dashboard_generating_state/screen.png` |
| `a777c37ff51dd7a794aacbe76b43eb827992e29ea2bcbbd2af528f3c1e9602c9` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/studio_dashboard/code.html` |
| `764ce2d720462828f7f73ea19682971372fa7cd19936a8bcf09e119da7b5e464` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/studio_dashboard/screen.png` |
| `111cf208bdea2f04501f9042aa2220404ffc5cb895cbd4c5cc36989498b58049` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/studio_settings_api_webhooks/code.html` |
| `624349f83485ebe1cd0b93537fe974ad49a28b24452120710a5ff292b713fb72` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/studio_settings_api_webhooks/screen.png` |
| `0c5d98fecdefe49b4321d11cc3629ffee5d36cf7ce31efb9a3ff873928e81772` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/studio_settings_brand_kits_empty_state/code.html` |
| `fc083213c9aac8f097c045fc723d550d68215843d0bf2ec48d586d0a1ad8d399` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/studio_settings_brand_kits_empty_state/screen.png` |
| `907e3f55b0888210a62aeacdc986e93f038b16b7a9c2d4f8fc6ecb2627df39b9` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/studio_settings_brand_kits/code.html` |
| `03569295457fa34494a11f9d289e52f0fa0c706e72fece56e9c2f02fdb941cf9` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/studio_settings_brand_kits/screen.png` |
| `5aebdebee1ff462d5815b541981b97639c5ba4b409de99cbd867853eea70cab8` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/studio_settings_edit_member_permissions_drawer/code.html` |
| `e49a75637b61e3d20eefe9865e664a22bfad40b0b4b7a7e658166b2de59f646c` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/studio_settings_edit_member_permissions_drawer/screen.png` |
| `bbd030cee41744d59c76993cd3300c25308018c5526ebae95b24dbddd2941db9` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/studio_settings_team_access_empty_state/code.html` |
| `b4a02e9ed54fb909aaf1be4250a0ee30cfb690b2ef726ca608fa52f3cab40538` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/studio_settings_team_access_empty_state/screen.png` |
| `e7dc2ecab03e6b5b09d8e962e77d7c551a4501307da90c5e8ce09237d071941d` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/studio_settings_team_access/code.html` |
| `ad6726d687915b1c81de8be38b591ebcbcfeefc585e767cdeec2d63abd7755e4` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/studio_settings_team_access/screen.png` |
| `38c5fc7daf9b4beac2c33d1c495315f83f57ebb036437bb3bb9f57ceab2267cb` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/studio_settings_transfer_ownership_archive_modal/code.html` |
| `4d90ec2d7773aad7371a089e19ec5164c4c888e5ab203083572be0fdb6d8d29b` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/studio_settings_transfer_ownership_archive_modal/screen.png` |
| `082c5737b2c9563c24ee5437084ebac49ad738ac619ad9795ae512baf42422b8` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/studio_settings_unsaved_changes_dns_conflict_state/code.html` |
| `eeb7e1dc80de92277a1db4aa529ee3963d735dca5c5c85420764ca9257c9bb73` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/studio_settings_unsaved_changes_dns_conflict_state/screen.png` |
| `538a02af2370b034897b69a53e49eb5125b0219236d604d1e3d4732e174429b7` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/studio_settings_workspace_defaults/code.html` |
| `bacee20f0f8ce1ba906730566042f6a142dc2f73b5ac8007723afd37ce14ef9c` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/studio_settings_workspace_defaults/screen.png` |
| `391b147be4ca68ad6bbb154fde09bc2789544dd79391ca6e0e91ca9628931392` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/text_to_video_studio_create_text_to_video/code.html` |
| `9e531ba4f0cb9e4723884fe56db7b973c6efa2fa5c8fb97e9362c412a65f6532` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/text_to_video_studio_create_text_to_video/screen.png` |
| `93ecb5c828676d8b0361b026f88622229843159c869e741edecaee0e873e4db1` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/usage_compute_metering/code.html` |
| `072c7ea9ede71d7861a2e24277dd6b7caa44f60a17c516688622dc4492af71b7` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/usage_compute_metering/screen.png` |
| `b78c84d5b749d37f2ccbc3f20efad638004a0b413b8a49e440d84ebc9f1f5b6e` | `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/vividgen_studio_engine/DESIGN.md` |

