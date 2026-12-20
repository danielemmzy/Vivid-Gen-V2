// Approved Stitch launch-artifact inventory used by the visual fidelity harness.
//
// Source of truth: docs/audits/2026-12-08_STITCH_SCREEN_TO_V2_MAPPING.md
// (58 artifacts: 35 launch scope, 23 approved exclusions). This file only adds
// the capture coordinates (route, viewport, state) needed to compare the real
// application against the approved reference frame; it does not change scope.
//
// Reference frames live in
//   design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/<id>/screen.png

export const REFERENCE_ROOT =
  "design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign";

/** Desktop reference frames were captured at this CSS viewport. */
export const DESKTOP_VIEWPORT = { width: 1600, height: 1280 };

/**
 * Launch artifacts. `viewport` is the reference frame's own pixel size so the
 * comparison is dimensionally exact. `state` selects deterministic fixture data;
 * `blocked` records an owner/backend dependency that keeps the control gated.
 */
export const LAUNCH_ARTIFACTS = [
  {
    id: "studio_dashboard",
    route: "/dashboard",
    viewport: { width: 1600, height: 1280 },
    state: "populated",
  },
  {
    id: "studio_dashboard_empty_state",
    route: "/dashboard",
    viewport: { width: 1600, height: 1280 },
    state: "empty",
  },
  {
    id: "studio_dashboard_generating_state",
    route: "/dashboard",
    viewport: { width: 1600, height: 1318 },
    state: "generating",
  },
  {
    id: "projects_library_1",
    route: "/projects",
    viewport: { width: 1600, height: 1321 },
    state: "populated",
  },
  {
    id: "projects_library_2",
    route: "/projects",
    viewport: { width: 1600, height: 1280 },
    state: "populated",
  },
  {
    id: "projects_library_no_search_results_state",
    route: "/projects?q=zzz-no-match",
    viewport: { width: 1600, height: 1280 },
    state: "no-results",
  },
  {
    id: "mobile_projects_library",
    route: "/projects",
    viewport: { width: 536, height: 1600 },
    state: "populated",
    mobile: true,
  },
  {
    id: "mobile_projects_vault_empty_states",
    route: "/projects",
    viewport: { width: 706, height: 1600 },
    state: "empty",
    mobile: true,
  },
  {
    id: "create_studio",
    route: "/create",
    viewport: { width: 1600, height: 1280 },
    state: "default",
  },
  {
    id: "mobile_studio_quick_create",
    route: "/create",
    viewport: { width: 706, height: 1600 },
    state: "default",
    mobile: true,
  },
  {
    id: "text_to_video_studio_create_text_to_video",
    route: "/create/text-to-video",
    viewport: { width: 1257, height: 1600 },
    state: "default",
  },
  {
    id: "mobile_ingest_upload_transfer_progress",
    route: "/create/image-to-video",
    viewport: { width: 621, height: 1600 },
    state: "default",
    mobile: true,
  },
  {
    id: "generations_library",
    route: "/generations",
    viewport: { width: 1600, height: 1280 },
    state: "populated",
  },
  {
    id: "generation_detail_view_generations_id",
    route: "/generations/{completedGenerationId}",
    viewport: { width: 1600, height: 1312 },
    state: "completed",
  },
  {
    id: "generation_detail_view_in_flight_processing_state",
    route: "/generations/{processingGenerationId}",
    viewport: { width: 1238, height: 1600 },
    state: "processing",
  },
  {
    id: "generation_detail_view_failed_recovery_state",
    route: "/generations/{failedGenerationId}",
    viewport: { width: 1392, height: 1600 },
    state: "failed",
  },
  {
    id: "project_storyboard_ai_director",
    route: "/projects/{plannedProjectId}",
    viewport: { width: 1563, height: 1600 },
    state: "plan-ready",
  },
  {
    id: "project_storyboard_empty_ai_director_brief_state",
    route: "/projects/{emptyProjectId}",
    viewport: { width: 1336, height: 1600 },
    state: "no-plan",
  },
  {
    id: "multi_track_video_timeline_empty_assembly_state",
    route: "/projects/{emptyTimelineProjectId}",
    viewport: { width: 1600, height: 1280 },
    state: "empty-timeline",
  },
  {
    id: "multi_track_video_timeline_sequence_editor",
    route: "/projects/{editorProjectId}",
    viewport: { width: 1600, height: 1300 },
    state: "timeline",
  },
  {
    id: "multi_track_video_timeline_master_render_processing_state",
    route: "/projects/{renderingProjectId}",
    viewport: { width: 1600, height: 1280 },
    state: "rendering",
  },
  {
    id: "project_storyboard_master_cut_export_modal_state",
    route: "/projects/{exportableProjectId}",
    viewport: { width: 1600, height: 1280 },
    state: "exports",
    blocked: "export quote/approval contract (PD-72/73) — creation stays gated",
  },
  {
    id: "mobile_shot_detail_version_picker",
    route: "/projects/{versionedProjectId}",
    viewport: { width: 706, height: 1600 },
    state: "versions",
    mobile: true,
  },
  {
    id: "render_monitoring_mobile",
    route: "/projects/{renderingProjectId}",
    viewport: { width: 445, height: 1600 },
    state: "rendering",
    mobile: true,
  },
  {
    id: "render_monitoring_minimal_mobile",
    route: "/projects/{renderingProjectId}",
    viewport: { width: 546, height: 1600 },
    state: "rendering",
    mobile: true,
  },
  {
    id: "credits_billing_minimalist",
    route: "/credits",
    viewport: { width: 1600, height: 1332 },
    state: "populated",
  },
  {
    id: "credit_packs_invoicing",
    route: "/credits",
    viewport: { width: 1455, height: 1600 },
    state: "packs",
    blocked: "credit pack prices / currency / Polar product ids (owner decision)",
  },
  {
    id: "mobile_account_credits_top_up",
    route: "/credits",
    viewport: { width: 509, height: 1600 },
    state: "packs",
    mobile: true,
    blocked: "credit pack prices / currency / Polar product ids (owner decision)",
  },
  {
    id: "credits_ledger_settlement",
    route: "/admin/review",
    viewport: { width: 1567, height: 1600 },
    state: "review-cases",
    role: "admin",
  },
  {
    id: "brand_kit_editor_modal",
    route: "/brand-kits",
    viewport: { width: 1600, height: 1280 },
    state: "editor-open",
  },
  {
    id: "studio_settings_brand_kits",
    route: "/brand-kits",
    viewport: { width: 1563, height: 1600 },
    state: "populated",
  },
  {
    id: "studio_settings_brand_kits_empty_state",
    route: "/brand-kits",
    viewport: { width: 1440, height: 1600 },
    state: "empty",
  },
  {
    id: "mobile_asset_vault",
    route: "/storage",
    viewport: { width: 596, height: 1600 },
    state: "populated",
    mobile: true,
  },
  {
    id: "studio_settings_workspace_defaults",
    route: "/storage",
    viewport: { width: 1380, height: 1600 },
    state: "usage",
    blocked: "no workspace-defaults resource (backend contract absent)",
  },
  {
    id: "studio_settings_transfer_ownership_archive_modal",
    route: "/projects",
    viewport: { width: 1600, height: 1280 },
    state: "project-actions",
    blocked: "project archive/ownership transfer contract absent",
  },
];

export const APPROVED_EXCLUSIONS = [
  "invite_member_modal_drawer",
  "invite_member_modal_seat_limit_reached_state",
  "invite_member_modal_validation_error_state",
  "mobile_batch_multi_take_ingest_queue",
  "mobile_camera_ingest_active_recording_state",
  "mobile_camera_ingest_network_drop_local_buffer_state",
  "mobile_camera_ingest_paused_hold_state",
  "mobile_camera_video_ingest_sheet",
  "mobile_ingest_all_pipeline_stages_ready",
  "mobile_ingest_completed_processing",
  "mobile_ingest_device_files_batch_staging",
  "mobile_ingest_pipeline_failure_resync_state",
  "provider_cost_reconciliation",
  "studio_settings_api_webhooks",
  "studio_settings_edit_member_permissions_drawer",
  "studio_settings_team_access",
  "studio_settings_team_access_empty_state",
  "studio_settings_unsaved_changes_dns_conflict_state",
  "usage_compute_metering",
  "screenshot_15.png",
  "screenshot_18.png",
  "screenshot_275.png",
  "screenshot_276.png",
];
