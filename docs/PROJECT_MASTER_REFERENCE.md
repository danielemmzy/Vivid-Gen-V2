# Vivid Gen V2 — Project Master Reference

> **Evidence date:** 2026-11-25 (repository inspection). This is a source-oriented guide, not a production-readiness certification. The working tree contains substantial pre-existing edits and untracked files. Runtime/database statements below are only attributed to prior roadmap notes unless re-checked in this task. No test suite, database, provider account, or deployment was exercised for this document.

## 1. Project overview

Vivid Gen V2 is a web studio for creating AI-assisted images, video, audio, and storyboard-based productions. In plain terms, a user can sign in, create work, submit generations, organize media into projects, and progress toward a rendered video. Its value is combining generation with project, asset, credit, and render workflows.

Technically it is a Next.js application for the UI and authentication, a FastAPI service for product APIs and generation orchestration, PostgreSQL split into `auth` and `core` schemas, Redis/ARQ for application-side work, and private S3-compatible storage for media. Fal is the primary durable inference queue; Modal is also represented for Wan workloads. The source includes a broad product surface, but the roadmap marks important end-to-end, operational, and hosted-provider checks as open. Treat it as actively developed, not verified production-ready.

**Users:** creators using image/video/audio tools; project-based creators assembling scenes; support/admin/operator roles for limited operations. The repository does not establish a broader enterprise tenant model.

## 2. Product scope and boundaries

### Implemented in source

- Email/password auth, verification, password reset, sessions, and Polar checkout/portal/webhook integration in Next.js.
- Standalone image/video/avatar/translation/audio-replacement generation routes and generation library/detail UI.
- Projects, shots, characters, products, storyboard planning, plan jobs, production budgets/tasks/dependencies, editor timeline, preview/final renders, exports, brand kits, asset library, uploads, and media search/import code.
- Credits and usage APIs, model catalog and estimates, provider callbacks, health and metrics routes.
- Background worker and scheduler processes, provider-cost reconciliation, moderation, storage, and FFmpeg media tooling.

Presence in source does not establish complete user-facing behavior or successful production execution. The roadmap leaves reliability, ownership, lifecycle, commercial configuration, UX, and operational release gates open.

### Planned or incomplete

The roadmap prioritizes exactly-once credit settlement, callback/retry safety, ownership and RLS verification, private upload/output lifecycle, resumable storyboard production, complete user journeys, understandable billing/history, accessible project libraries, observability, backups, and verified live provider economics. See [PRODUCTION_ROADMAP.md](PRODUCTION_ROADMAP.md) for the detailed release gates and phase status.

### Boundaries and unsupported claims

- This is V2 only. The separate V1 repository/database is not an implementation target; do not copy its Prisma generation/billing schema.
- No evidence here establishes hosted production schema state, live provider/webhook configuration, complete backup/restore, or release readiness.
- Do not enable paid generation or payments until provider config, webhook security, idempotency, and credit reconciliation are verified.
- Roadmap requirements and suggestions (including Pictory as workflow inspiration) are direction, not proof that a feature exists.
- No rejected product concept beyond these documented architecture boundaries was verified. Do not infer undocumented decisions.

## 3. Architecture overview

```mermaid
flowchart LR
  U[Creator] --> W[Next.js UI and Better Auth]
  W -->|signed internal identity request| A[FastAPI product API]
  W -->|Prisma auth operations| DB[(PostgreSQL: auth + core)]
  A -->|Alembic-owned product data| DB
  A --> R[(Redis)]
  R --> Q[ARQ worker]
  S[Scheduler service] --> DB
  A --> F[Fal queue / callbacks]
  A --> M[Modal Wan provider / callback]
  A --> O[S3 private media]
  Q --> O
  Q --> FF[FFmpeg / FFprobe]
  A --> X[Polar, email/SES, AI planning, stock/audio providers]
  F -->|webhook| A
  M -->|webhook| A
  P[Polar webhook] --> W
```

The frontend owns auth UI and `auth` data. FastAPI owns product/generation API and `core` data. The schemas may share a PostgreSQL database but have separate migration histories and owners. Frontend calls the backend through `frontend/src/lib/backend.ts`; the backend verifies signed internal identity headers. Fal owns long-running inference; ARQ handles application post-processing, not a competing inference queue. The scheduler is a separate process so multiple API replicas do not each run sweeps.

## 4. Technology stack

Versions below are package declarations/lockfile constraints, not a claim about installed runtime versions.

| Technology | Evidence and use |
|---|---|
| Python 3.12 target, FastAPI `>=0.116,<1`, Pydantic Settings 2, SQLAlchemy 2, Alembic 1 | Backend API, settings, persistence, migrations. See `backend/pyproject.toml`, `requirements.txt`, `app/`. |
| PostgreSQL 16 Alpine in local compose | Shared database; `core` via backend/Alembic, `auth` via frontend/Prisma. |
| Redis 7, ARQ | Application-side asynchronous jobs, rate limiting/locks; compose defines Redis, worker, scheduler. |
| Next.js `^15.2.3`, React `^19.0.0`, TypeScript `^5.8.2` | Frontend app router, server/client UI. `frontend/package.json`. |
| Better Auth `^1.4.9`, Prisma `^6.6.0` | Auth/session implementation and auth schema migrations. |
| Tailwind CSS 4, Radix UI, Base UI, CVA, Lucide, Sonner | Styling, accessible primitives, icons, variants, notifications. |
| Fal client, Modal client, S3/Boto3, FFmpeg/FFprobe | Generation providers, object storage, local media processing. |
| Polar SDK and `@polar-sh/better-auth` | Credit pack checkout, customer portal, order-paid webhook integration. |
| Prometheus client, Sentry integration | Metrics and optional error reporting. |
| Playwright and Node test runner; pytest | E2E/browser and unit tests in frontend; backend test suites. Not run for this document. |

## 5. Project directory structure

- `backend/app/main.py`: FastAPI setup, middleware, exception mapping, metrics, router registration.
- `backend/app/core/`: configuration, security, domain constants/errors, dependencies.
- `backend/app/routers/`: HTTP endpoints grouped by feature.
- `backend/app/models/`: SQLAlchemy `core` entities.
- `backend/app/schemas/`: request/response contracts.
- `backend/app/services/`: generation, credits, providers, planning, production, editor, storage, export, media.
- `backend/app/jobs/`, `workers/`, `scheduler/`: queued tasks, ARQ worker, independent scheduler.
- `backend/alembic/versions/`: append-only product schema migrations; current source contains revisions `0001`–`0019`.
- `backend/docker-compose.yml`: local Postgres, Redis, API (host 8001), worker, scheduler.
- `frontend/src/app/`: public/auth/main routes and API handlers.
- `frontend/src/components/`: shared and feature UI, forms, studio/editor/project components.
- `frontend/src/actions/`: server actions for product operations.
- `frontend/src/lib/`, `server/`: backend client, auth, validation, DB and utilities.
- `frontend/prisma/schema.prisma`, `frontend/prisma/migrations/`: auth schema only.
- `docs/`: roadmap, readiness/security audits, infrastructure guides, editor/asset plan, performance notes, ADR/agent references.
- `infra/terraform/`: AWS storage infrastructure code and adoption/audit materials; existence does not prove deployment.
- `documentary-mefo/`, `scrollcraft/`, `rea/`: additional project assets/tools in repository; not core runtime service directories.

## 6. Database and data model

### Ownership and migration state

- `auth` schema: Better Auth user/session/account/verification plus `User.credits` and `User.role`, in Prisma. Prisma file explicitly says it must not acquire generation-shaped tables.
- `core` schema: product data in SQLAlchemy/Alembic. `backend/alembic/env.py` sets `version_table_schema` from `DATABASE_SCHEMA` (default `core`). Alembic source currently runs through `0019_asset_image_key_unique`; no live migration state was queried in this task.
- Roadmap records local Docker `core` at `0018` on 2026-11-12. That historical observation is superseded as a current-code statement by source revision `0019`, but does not establish that any database has applied `0019`.

### Main entities

`core` model modules define: `ai_model`; `generation`; `generation_attempt`; `credit_transaction`; `project`; `shot`; `character`; `product`; `asset`; `brand_kit`; `production`; `production_plan`; `production_budget`; `production_task`; `production_task_dependency`; `planning_job`; `render_job`; `export`; `caption_track`; `user_entitlement`; `provider_health`; `provider_cost_record`; `webhook_event`.

The dominant ownership key is a logical `user_id` referencing `auth.user.id`; cross-schema foreign keys are intentionally avoided. Projects own shots, assets, products, characters, productions and render/export work. Generations can link to project/production/shot/character and model. Production plans, budgets, tasks and dependencies represent orchestration. Credit ledger rows record signed integer amount, before/after balances, type, optional generation and external reference. Generation rows track provider IDs, input/output keys, estimate/actual costs, reserved/charged credits and lifecycle timestamps. Provider costs use numeric USD values and source/reconciliation metadata. Webhook events carry provider event IDs and processed/error fields.

Prisma `auth` models:

- `User`: id, name, unique email, verification flag, image, timestamps, integer credits (default 100), role (default `user`).
- `Session`: id, expiry, unique token, timestamps, IP/user-agent, user FK with cascade, user index.
- `Account`: provider/account identifiers, user FK with cascade, token/password-related fields and timestamps.
- `Verification`: identifier, value, expiry and timestamps.

Migrations establish constraints and RLS policies, but precise policy effectiveness depends on database role/session context and was not tested here. Never rely on frontend filtering for ownership. Consult migration SQL and service query predicates for the exact constraint/policy before changing a table. Migration chain is `0001_generation_platform` through `0019_asset_image_key_unique` in source.

```mermaid
erDiagram
  AUTH_USER ||--o{ PROJECT : owns
  AUTH_USER ||--o{ GENERATION : owns
  PROJECT ||--o{ SHOT : contains
  PROJECT ||--o{ ASSET : contains
  PROJECT ||--o{ PRODUCTION : runs
  PRODUCTION ||--o{ PRODUCTION_TASK : schedules
  PRODUCTION ||--o{ PRODUCTION_PLAN : plans
  PRODUCTION ||--o{ PRODUCTION_BUDGET : budgets
  GENERATION }o--|| AI_MODEL : uses
  GENERATION ||--o{ GENERATION_ATTEMPT : records
  GENERATION ||--o{ CREDIT_TRANSACTION : settles
  PROJECT ||--o{ RENDER_JOB : renders
  ASSET ||--o{ EXPORT : exports
```

Relationships are simplified; nullable links and additional entities/constraints are omitted. Verify actual FK definitions in migrations before schema changes.

## 7. Authentication, authorization and security

- Better Auth uses email/password, email verification, reset links, sessions/cookies and a Prisma adapter. Session revocation on password reset is enabled. Verification/reset emails use a configured transport, including SES support.
- Frontend backend helper signs requests with an internal shared secret; FastAPI verifies identity/signature and timestamp tolerance. Never accept a client-supplied role as authority.
- API dependencies include verified-email checks on generation, upload, project, production/workflow paths and role checks on admin paths. Admin role strings include admin, billing, moderator, support, operator depending on endpoint; see `backend/app/routers/admin.py` and `core/security.py`.
- Project and asset ownership must be checked in every API, worker, callback, presign/download, and storage path. RLS exists in migration history; actual deployed role behavior remains a release gate.
- Fal webhook signatures are verified via JWKS with replay tolerance as described in backend docs/source; Modal has a separate HMAC secret. Polar webhook flows through Better Auth plugin and calls backend purchase endpoint with order ID idempotency.
- Uploads have MIME allowlist and size limits configured in backend settings. S3 URLs are presigned with configured TTL. Content sniffing, deletion/abandoned upload cleanup, and all callback authorization paths require runtime verification.
- Security headers, CORS, request context, rate limiting, typed errors and production configuration validation exist in source. Production startup demands HTTPS public URL/origins and suitable secrets/tokens/provider values.
- Do not log secrets, signed URLs, media contents, prompts unnecessarily, or raw provider payloads. Auth account token fields are sensitive.

## 8. API reference

FastAPI defaults `api_prefix` to `/api/v1`; `/health/*` and `/metrics` are unprefixed. `main.py` is the registration source. The tables below are source-verified against router decorators, model definitions and frontend server actions. `backendFetch` sends signed user identity; routers using `current_user_id` also run rate limiting and RLS-scoped DB sessions. “Verified email” means the router dependency checks the auth user row. Request summaries list material fields, not every default. Responses are described only to the granularity established by response schemas/handler code; several handlers return untyped dictionaries.

### Common contract and errors

- Browser page/action calls first establish a Better Auth session and redirect unauthenticated users to `/auth/sign-in`; `backendFetch` signs the service request. This is service-to-service auth, not a browser bearer token.
- Validation failures are FastAPI/Pydantic 422. `VividGenError` becomes `{ "error": { ... } }` at its declared HTTP status. Unexpected errors become generic 500 `{ "detail": "Internal server error" }`; native `HTTPException` uses FastAPI's `detail` shape. Relevant observed states include 401 invalid provider signature, 403 unowned media/role/verification restriction, 404 missing or non-owned project/resource, 409 invalid lifecycle/not-ready project, 422 invalid fields or source file, 429 rate limits, 502 stock provider failure and 503 readiness/disabled generation. Exact error codes remain feature-specific in `core/exceptions.py` and service paths.
- Unless stated otherwise, user-facing routes require signed identity and owner-scoped access. Explicitly verified-email-gated groups: generations, uploads, projects, productions, workflows. Other groups still require identity but do not all require verification at router level.
- OpenAPI is disabled in production; do not infer that an endpoint is public merely because it has no browser session UI.

### Health, metrics and internal callbacks

| Method and route | Input → response | Auth / frontend use |
|---|---|---|
| `GET /health/live` | No input → liveness result from monitoring health module. | No user auth; container health check. |
| `GET /health/ready` | No input → readiness object; returns 503 if not ready. | No user auth; load balancer/ops. |
| `GET /metrics` | Optional `X-Metrics-Token` → Prometheus text. | In production invalid/missing token returns 404; no product UI consumer. |
| `POST /api/v1/webhooks/fal` | Raw provider body + Fal request-id, user-id, timestamp and signature headers → `handle_fal_webhook` result. | Provider signature/JWKS validation; invalid signature 401. No browser consumer. |
| `POST /api/v1/webhooks/modal` | Raw body + timestamp/signature headers → Modal handler result. | HMAC validation; invalid signature 401. No browser consumer. |

### Generations, catalog and uploads

| Method and route | Request | Response / consumer |
|---|---|---|
| `POST /api/v1/generations/text-to-image` | `TextToImageRequest`: `prompt` (1–5000), optional `model`, `quality_mode` low/medium/high, `aspect_ratio`, `num_images` 1–4; optional `Idempotency-Key`. | `GenerationResponse` (id/status/type/model, reservation/charge and provider cost fields, output/thumbnail/error fields, created time); `actions/generation.ts` → text-image form. |
| `POST /api/v1/generations/image-to-image` | Prompt, `input_s3_key`, optional model and quality; optional idempotency header. | Same response; image-edit form. |
| `POST /api/v1/generations/text-to-video` | Prompt, optional model, quality, duration 5/10, resolution 420p/720p, aspect ratio; idempotency header. | Same response; text-video form or workflow action. |
| `POST /api/v1/generations/image-to-video` | Prompt, input key, optional model/quality, duration 5/10, resolution 420p/720p, optional aspect ratio; idempotency header. | Same response; image-video form. |
| `POST /api/v1/generations/avatar` | `image_s3_key`, `audio_s3_key`, optional duration 1–900, model default `omnihuman-1.5`; idempotency header. | Same response; avatar form / photo-to-video legacy modal action. |
| `POST /api/v1/generations/video-translation` | `video_s3_key`, target language (2–10 chars), optional source duration 1–900, `lip_sync` default true, optional model; idempotency header. | Same response; translate/dubbing forms. Model defaults according to lip-sync choice. |
| `POST /api/v1/generations/audio-replace` | Video/audio S3 keys, optional duration 1–900, model default `audio-replace`; idempotency header. | Same response; audio-replace form. |
| `GET /api/v1/generations?limit=50&offset=0` | Query limit 1–100 and offset ≥0. | `{generations, limit, offset, has_more}`; `listGenerations` → library, server-loaded page. |
| `GET /api/v1/generations/{generation_id}` | Path ID. | `GenerationResponse`; detail page and polling/action. Not found or non-owned is a domain failure. |
| `PATCH /api/v1/generations/{generation_id}` | `{title}` length 1–200. | `GenerationResponse`; rename action/library. |
| `POST /api/v1/generations/{generation_id}/cancel` | Path ID, no body. | `GenerationResponse`; detail action. Service decides whether state permits cancellation. |
| `GET /api/v1/models` | No request parameters; handler has no auth dependency. | `{models: [...]}` from catalog cache; `actions/models.ts`, creation forms, project detail. Exact catalog fields are sourced from catalog model types, not the route schema. |
| `POST /api/v1/models/estimate` | Generation type, optional model ID, quality, duration, resolution, aspect ratio and image count. | `GenerationEstimateResponse`: model/provider, estimate and reserve costs, credits, capabilities and note; generation forms. Quote is non-mutating; create revalidates/reserves. |
| `POST /api/v1/models/estimate-production` | Video generation type, target duration 5–600, quality, optional model, 420p/720p and aspect ratio. | `ProductionEstimateResponse`: model/provider, shot/runtime estimate, cost/reserve, capabilities/included/excluded/note; model action. |
| `POST /api/v1/uploads/presign` | `{file_name, content_type, purpose}`; purpose defaults `media`, 1–191 safe chars. | `{url, key}`; generation/project actions upload directly to S3. Verified email; disallowed MIME yields typed unsupported-upload error. Presign does not itself register a project asset. |

`GenerationResponse` fields from `backend/app/schemas/generation.py`: `id`, `status`, `type`, `model_id`, optional duration/resolution/aspect/title, `credits_reserved`, `credits_charged`, estimated/actual provider cost and source, retry count, output/thumbnail URL, error code/message and created time. `has_more` is explicit, not inferred from page length.

### Projects, storyboard, editor and rendering

All routes below are `/api/v1/projects...`, require verified email, and use the current signed user/owner scope. Frontend consumers are primarily `actions/projects.ts`, `actions/director.ts`, `actions/productions.ts`, and `components/projects/*`.

| Method and route | Request | Response/use |
|---|---|---|
| `POST /projects` | Title (1–200), optional description, aspect ratio default 16:9, resolution default 1080p. | Project object; create-project action and projects list. |
| `GET /projects?limit=50&offset=0` | Pagination query (bounded in handler). | `{projects, limit, offset, has_more}`; projects page/list. |
| `GET /projects/{project_id}` | Path ID. | Project object with plan, timeline/render revisions and shots/characters/assets as constructed by handler; project overview/editor page. |
| `PATCH /projects/{project_id}` | Partial `title` and/or `description`; explicit null clears description. | Updated project; rename/edit actions. |
| `POST /projects/{project_id}/characters` | Name, optional description, 1–6 reference S3 keys, optional voice ID. | Character/project payload; storyboard character editor. |
| `GET /projects/{project_id}/characters` | Path ID. | Character collection; project component. |
| `POST /projects/{project_id}/shots` | Prompt 1–2000, optional camera notes, duration 3–15 (default 5), up to 4 character IDs, optional model ID. | Shot payload; storyboard editor. |
| `POST /projects/{project_id}/shots/{shot_id}/submit` | No body. | Shot payload (includes generation preview fields where available); submit-shot action. |
| `POST /projects/{project_id}/shots/{shot_id}/regenerate` | Optional prompt (max 2000); prior attempt retained in history. | Updated shot payload; versioning controls. |
| `POST /projects/{project_id}/shots/{shot_id}/select-version` | `{generation_id}`. | Updated shot payload; choose a prior generation. |
| `GET /projects/{project_id}/shots/{shot_id}/versions` | Path IDs. | `{shot_id, selected_generation_id, versions}` with fresh previews; project detail. |
| `GET /projects/{project_id}/shots/{shot_id}/estimate` | Path IDs. | Editor estimate fields (model, seconds, credits, provider cost, balance, affordability, read-only/basis); editor. |
| `POST /projects/{project_id}/plan` | `PlanRequest` (Director inputs in `routers/projects.py`); synchronous plan generation. | Project/production plan result; director action. |
| `POST /projects/{project_id}/plan-jobs` | Same plan input; returns 202. | Planning job state; director form starts background planning and polls. |
| `GET /projects/{project_id}/plan-jobs/{job_id}` | Path IDs. | Planning job status/result; progress poll. |
| `POST /projects/{project_id}/plan-jobs/{job_id}/retry` | Path IDs, no body; reuses stored request. | 202 planning job; retry control. |
| `POST /projects/{project_id}/approve-plan` | Optional `{plan}` edited plan; omitted/null uses stored plan. | Project/production plus shots, skipped scene reasons and optional warnings; plan-review action. Approval itself is documented in frontend action comments as no credit spend. |
| `POST /projects/{project_id}/generate` | No body. | Production ID and tasks enqueued in result; paid execution step. |
| `POST /projects/{project_id}/cancel` | No body. | Updated project; project cancellation action. |
| `GET /projects/{project_id}/assets?kind=audio|image` | Kind defaults audio. | `{assets}` with metadata and preview URLs; editor audio/image panels. |
| `POST /projects/{project_id}/assets` | S3 key, filename, MIME, optional duration, kind audio/image. | `{asset, idempotent?}`; editor upload registration. Handler validates project ownership/object key and probes audio duration where possible. |
| `PUT /projects/{project_id}/editor-timeline` | `{timeline, base_revision?}`; revision is server-owned and prevents stale saves. | `{saved, revision, editor_timeline, rendered_revision}`; editor autosave. Invalid references/schema produce typed validation errors; stale base revision can conflict. |
| `POST /projects/{project_id}/render-editor` | Optional body `{purpose:"master"}`; default master. | 202-style queued result with production/render job identifiers/message (frontend types differ slightly between old/new helpers); final editor render. |
| `POST /projects/{project_id}/preview-render` | No body. | Accepted preview job; separate low-res preview, does not promote master or charge credits per editor plan. |
| `GET /projects/{project_id}/render-jobs/{job_id}` | Path IDs. | Render job status/progress/result fields; editor poll. |
| `GET /projects/{project_id}/render-job` | Path ID. | `{render_job: RenderJob|null}` latest job; editor state. |
| `GET /projects/{project_id}/production-tasks` | Path ID. | Production task collection; project progress view. |

### Productions

Router has verified-email dependency; frontend `actions/productions.ts` consumes the read, cancel and resume routes. Approve/start/validate are present in backend but a direct frontend action consumer was not found in the inspected actions; project generation/approval also exists in project routes.

| Method and route | Request / response summary |
|---|---|
| `GET /api/v1/projects/{project_id}/productions` | No body → `{productions}`. |
| `GET /api/v1/productions/{production_id}` | No body → production object. |
| `GET /api/v1/productions/{production_id}/plan` | No body → plan payload. |
| `POST /api/v1/productions/{production_id}/validate` | No body → validation result/issues. Exact fields are handler-defined. |
| `POST /api/v1/productions/{production_id}/approve` | No body → approved production result; lifecycle/state checks may reject. |
| `POST /api/v1/productions/{production_id}/start` | No body → start result / scheduled tasks. |
| `POST /api/v1/productions/{production_id}/resume` | Optional `{shot_id}` → `{production_id, resumed, retried_shot_ids, tasks_enqueued, preserved_completed_shots}` in frontend action type. |
| `POST /api/v1/productions/{production_id}/cancel` | No body → production object/result. |
| `GET /api/v1/productions/{production_id}/budget` | No body → `{budget, ledger}`. |
| `GET /api/v1/productions/{production_id}/tasks` | No body → task collection. |
| `GET /api/v1/productions/{production_id}/dag` | No body → `{tasks, edges}`. |
| `GET /api/v1/productions/{production_id}/attempts` | No body → `{attempts}`. |

Exact mutation results and transition-specific errors are defined in `backend/app/routers/productions.py`; those untyped response contracts are not fully documented in frontend consumers.

### Credits, account, brand kits and exports

| Method and route | Input → response / frontend consumer |
|---|---|
| `GET /api/v1/credits/balance` | No body → `{credits, credit_usd_value}`; credits action/sidebar/page. |
| `GET /api/v1/credits/transactions` | No body → `{transactions}`; credits page. |
| `GET /api/v1/credits/packages` | No body → `{configured, packages, message}`; credits page. Authenticated. |
| `POST /api/v1/credits/purchase` | `{order_id, product_id}` → grant result. Called by signed Next.js Polar webhook relay, not a browser checkout. Product allowlist and unique external reference protect against unknown products/replay. |
| `GET /api/v1/account/entitlements` | No body → entitlement/plan data; no consumer found in current frontend actions. |
| `GET /api/v1/account/usage` | No body → period, usage, plan limits and balance fields; `actions/usage.ts` → credits page. |
| `GET /api/v1/account/export` | No body → product-data export; called server-side by Next route below. |
| `POST/GET/PATCH/DELETE /api/v1/brand-kits[/{brand_kit_id}]` | Create fields: name, logo/watermark/music keys, colors, font, caption style, CTA, voice, intro/outro asset IDs. Patch is partial. Responses expose presigned media URLs and kit fields; list wraps `{brand_kits}`, delete `{deleted, brand_kit_id}`. `actions/brand-kits.ts` and `/brand-kits`. |
| `POST /api/v1/projects/{project_id}/exports` | `{platform, aspect_ratio, codec="h264"}`; platforms youtube/tiktok/instagram_reels/instagram_feed/facebook/master; ratios 16:9/9:16/1:1/4:5. Returns typed export: id, project/variant IDs, platform, ratio, codec, status, error, download URL, created time. |
| `GET /api/v1/projects/{project_id}/exports` | No body → `{exports:[ExportResponse]}`; `actions/exports.ts` (consumer availability verified; page entry not found in current route inventory). |

### Media, assets, workflows and admin

| Method and route | Request → response / consumer and access |
|---|---|
| `POST /api/v1/media/presign-download` | `{key}` 1–1024 → `{url}`; key must be under that user's `generations/`, `uploads/`, or `previews/` prefix, else 403. |
| `GET /api/v1/media/providers` | No body → stock provider availability list; signed user. |
| `POST /api/v1/media/search` | `{query,kind?,orientation?,provider?,limit?}`; query 2–160 chars, kind image/video, orientation landscape/portrait/square, provider defaults pexels, limit 1–15 default 8 → `{provider,query,kind,results,count}`; result has external ID, preview URL, dimensions, duration, license, attribution, MIME; `actions/media.ts` and create forms. Requires the `stock_search` entitlement; provider not configured/rate limited/provider failure are typed errors. |
| `POST /api/v1/media/import-stock` | Provider, query, kind/orientation/external ID → imported asset key/type/license/attribution/source metadata; media action. Stale result/not configured/download failure returns domain error. |
| `GET /api/v1/assets/library?category=&q=&tier=` | Optional category/search/free-premium filter → catalog version, assets/categories/count/entitlement; project editor asset panel via `actions/projects.ts`. |
| `POST /api/v1/workflows/ads` | `product_name` 1–200, `product_description` 1–3000, optional audience/goal/style, platform default instagram_reels, duration 10–90 default 30, language default en → `{project_id, production_id, status, production_plan, source_visual_references}`. |
| `POST /api/v1/workflows/product-video` | Product name/description, up to 10 features, duration 15–120 default 30, language → same plan/project result. |
| `POST /api/v1/workflows/youtube` | Topic 1–500, duration 60–600 default 180, optional style/audience, language → same plan/project result. Source code notes that live factual research is not implemented for this workflow. |
| `POST /api/v1/workflows/url-to-video` | URL 1–2000, duration 15–300 default 60, optional style/language/article_text (max 15000) → same plan/project result; SSRF-safe source extraction and optional visual import may fail. |
| `POST /api/v1/workflows/url-to-video/preview` | `{url}` 1–2000 → `{url,title,description,article_text,word_count,visual_candidates}`; does not import assets. |
| `POST /api/v1/workflows/podcast` | `{audio_s3_key,duration_seconds?,style?,language?}`; duration 30–600 default 120 → same plan/project result using transcription text as source facts. |
| `POST /api/v1/workflows/presentation` | `{pptx_s3_key,duration_seconds?,style?,language?}`; duration 30–300 default 90 → same plan/project result. User key prefix is checked; PPTX extraction errors are typed 422. |
| `POST /api/v1/workflows/shorts` | `{source_video_s3_key,max_clips?}`; max clips 1–10 default 5 → `{project_id, clips:[{id,s3_key,duration_seconds,metadata}]}`. |
| `POST /api/v1/workflows/repurpose/{project_id}` | `{max_clips?}` 1–10 default 5 → clips object; source project must be owned and have completed output (otherwise 404/409). |
| `POST /api/v1/workflows/dubbing` | `{source_video_s3_key,target_language,lip_sync?}`; language 2–10 chars, lip sync defaults true → `GenerationResponse` shape from generation service; directly reuses translation generation path. |
| `POST /api/v1/admin/credits/adjust` | `{user_id, amount, reason}` → `{user_id,new_balance}`; admin/billing. |
| `GET /api/v1/admin/generations/flagged?limit=50` | Limit capped at 200 → flagged generation summaries; admin/moderator/support. Includes prompt in source response. |
| `GET /api/v1/admin/users/{user_id}/generations?limit=50` | Target user and limit → generation summaries; admin/support. |
| `PATCH /api/v1/admin/entitlements/{user_id}` | `{plan_key, overrides?}` → user/plan/overrides; admin/billing; unknown plan rejected. |
| `GET /api/v1/admin/operations/summary` | No body → 24h generation counts/provider health/metrics path; admin/support/operator. |

Workflow request classes live in `backend/app/workflows/`, not `backend/app/schemas/`. Current frontend server actions call those paths, but the exact body shape for every form is too broad to restate here; inspect the named workflow model and matching `frontend/src/components/create/*-form.tsx`. The route result types in `actions/workflows.ts` are client declarations, not FastAPI response schemas, so label them as consumer expectations rather than authoritative guarantees.

### Frontend HTTP/API routes and auth endpoints

- `GET /api/account/export` is a Next route requiring Better Auth session; it fetches `/account/export` from FastAPI and returns a downloadable JSON response. Errors are mapped by the handler.
- `/api/auth/[...all]` forwards Better Auth methods through the auth handler; auth UI/account pages use Better Auth client/server APIs for sign in, sign up, verification, reset, session, checkout and portal.
- `POST /api/fal` and `GET|POST /api/inngest` are retired compatibility routes: source returns HTTP 410 with messages that callbacks are handled by FastAPI and the generation queue moved to Fal. No ordinary server-action consumer was found.

## 9. Core workflows

### Standalone generation

User selects a tool and submits validated input → frontend action calls FastAPI → backend checks identity, verification, limits, moderation, model capability and price → reserves credits/creates generation and attempt → submits provider request → callback updates state → worker downloads/finalizes output into private storage → UI polls/listens for result → user previews/downloads. Failure handling may retry/fallback or release/refund; exact behavior depends on failure stage and provider. Verify exactly-once settlement and duplicate/out-of-order callbacks before enabling paid use.

### Project production

User creates project and brief → AI Director/planner produces a draft plan (synchronous plan or background plan job) → user reviews/approves scenes and budget → system builds production tasks and dependencies → worker/scheduler submits scene generations → user reviews versions and selects shots → editor saves timeline → render job creates output asset → export/download. Project/production/task/generation/asset/render/export records are involved. Retry/resume and partial-failure logic exist in source; end-to-end recovery is a release gate.

### Credits

Frontend checkout is created through Polar Better Auth plugin → Polar order-paid webhook identifies customer/product → Next.js calls backend `/credits/purchase` with order/product → backend grants through ledger using order ID idempotency → UI reads balance and transactions. Generation reserve/charge/refund also uses backend ledger and updates balance in shared database. Product IDs, amounts, webhook behavior and reconciliation need verified environment configuration.

### Authentication

Sign up/sign in through Better Auth → verification email → authenticated session and safe return to studio → signed backend requests. Password reset sends a time-limited link and revokes sessions. Email provider delivery and cookie/origin settings must be verified in deployment.

## 10. Frontend and user experience

### Browser pages and their responsibilities

The following is based on each route's current page source and imported components, not only navigation labels. “Backend/data” records observed server action calls; creation forms may do additional client-side upload work. Most signed-in routes redirect to `/auth/sign-in` when no session exists.

| Route | What the page does and primary actions | Main components/data and navigation |
|---|---|---|
| `/` | Public marketing page explaining studio, workflows, showcase, bundles/resources/FAQ; CTAs go to sign-in/create/projects/credits. | Custom landing component in `app/(landing)/page.tsx`; static content, no product API call observed. Uses `/images/vivid-creator-studio.jpg` hero image and related custom CSS. |
| `/auth/[authView]` | Better Auth sign-in/sign-up/verification/recovery views with brand art, theme toggle and links. | Better Auth `AuthView`, `authViewPaths`, Lottie mark; auth provider/API. |
| `/account/[accountView]` | Better Auth account/security subviews and return navigation. | Better Auth `AccountView` and `accountViewPaths`; session/auth API. |
| `/dashboard` | Home/studio overview with greeting, create quick starts, workflow shortcuts, recent work, balance/activity and verification notice. | `HomeDashboard`; server page calls generation/project/credit summary actions. Links into `/create`, `/generations`, `/projects`, `/credits` and workflow routes. |
| `/create` | AI Director brief entry; chooses supported movie models and starts a project/storyboard plan from a prompt. | `DirectorPromptForm`, model catalog, director actions (`/projects`, `/plan-jobs`, status polling). This is a plan/review flow, not a plain text-to-video request despite nearby naming. |
| `/create/text-to-image` | Prompt-led still image generation, model choice and estimate/submit. | `TextToImageForm`; catalog filtered to `text_to_image`; `/models`, `/models/estimate`, `/generations/text-to-image`, upload where needed. |
| `/create/image-to-image` | Upload/source image and describe a restyle/edit; model-aware estimate and submit. | `ImageToImageForm`; image model catalog and generation actions. |
| `/create/text-to-video` | Brief-led editable multi-scene movie creation, then plan/review, narration/captions/audio/branding and budget approval. | `TextToVideoForm`; supports project/Director orchestration and production estimates, not merely the single-shot text-video API. |
| `/create/image-to-video` | Reference-image-led storyboard/movie creation and review before rendering. | `ImageToVideoForm`; project/plan/editor workflow with source upload and generation/production APIs. |
| `/create/avatar` | Animate a portrait with supplied audio; duration-sensitive estimate and submit. | `AvatarForm`; presign, estimate and `/generations/avatar`. |
| `/create/translate` | Translate a source video into a target language with optional lip sync and estimate. | `TranslateForm`; upload/presign, estimate, `/generations/video-translation`. |
| `/create/dubbing` | Dubbing-specific source video/language flow. | `DubbingForm`; `/workflows/dubbing`; distinct page from translate, but backend deliberately reuses video-translation generation. |
| `/create/audio-replace` | Upload video plus replacement audio; duration estimate and submit. | `AudioReplaceForm`; uploads, estimate, `/generations/audio-replace`. |
| `/create/ads` | Build an ad brief from product/audience details into an editable production plan. | `AdsForm`; `/workflows/ads`, then project detail for plan approval/execution. |
| `/create/product-video` | Create a product-story production from product details. | `ProductVideoForm`; `/workflows/product-video`. |
| `/create/youtube` | Turn a topic into a long-form video plan. | `YoutubeForm`; `/workflows/youtube`. |
| `/create/url-to-video` | Review source extraction from a URL, then create a grounded production. | `UrlToVideoForm`; `/workflows/url-to-video/preview`, `/workflows/url-to-video`. |
| `/create/podcast` | Turn recording/voice/music inputs into a visual production. | `PodcastForm`; `/workflows/podcast`, uploads and production/project flow. |
| `/create/presentation` | Create a narrated visual production from a PPTX deck. | `PresentationForm`; upload plus `/workflows/presentation`. |
| `/create/shorts` | Find candidate clips/shorts from supplied long-form media. | `ShortsForm`; `/workflows/shorts`; result is a project with clip assets. |
| `/generations` | User-scoped, paged library across generation workflows; pagination and status/result navigation. | `GenerationsLibrary`, `listGenerations`; `/generations?limit&offset`; unverified email sees verification notice and empty initial list. |
| `/generations/[id]` | Inspect generation status/output/errors/cost and available retry/cancel/download actions. | `GenerationDetail`, `getGeneration`, polling and generation action endpoints. |
| `/projects` | Paged project library; create/open projects. Unverified email gets a notice and no initial list fetch. | `ProjectsList`, `listProjects`; `/projects`. |
| `/projects/[id]` | Project overview/storyboard, plan approval, scene versions, progress, and editor view. `?view=edit` only opens editor when project is unlocked and has a completed shot. | `ProjectDetail`, `getProject`, `getModelCatalog`; project/plan/production/assets/editor/render/export actions. This is the central navigation point for project work. |
| `/brand-kits` | Create/manage reusable identity assets and choices. | `BrandKitsList`, `listBrandKits`; brand-kit API. |
| `/credits` | Balance, one-time packs, usage/entitlement limits, transaction ledger and account data export. | Credit/usage server actions, `TopUpOptions`, cards, `ExportDataLink`; checkout uses Polar auth client; `/credits/*`, `/account/usage`, `/api/account/export`. |
| `/customer-portal` | Session-gated redirect into Polar customer portal. | `CustomerPortalRedirect`; Better Auth Polar portal plugin. |

### Shared shell and interaction patterns

The signed-in route group uses the shared app layout: sidebar navigation, responsive/collapsible sidebar, breadcrumb header, theme toggle, current user control, credit/upgrade entry points, providers and toast host. Sidebar groups are Workspace, Workflows and Advanced; nav routes are in `components/sidebar/sidebar-menu-items.tsx`. Page data loading is commonly server-side through `src/actions/*`, while forms, polling and editor interactions use client components. `backendFetch` is the product API gateway. Direct S3 PUTs use presigned URLs returned by `/uploads/presign`; an upload and project asset registration are separate actions.

### Existing, overlapping and unresolved screens

- `/create` and `/create/text-to-video` both reach a project/storyboard style of creation via different forms; `/create/image-to-video` is also an image-led storyboard rather than merely the single-generation endpoint. They are distinct routes and forms, with overlapping product outcome. Compare forms/actions before consolidating.
- `/create/translate` and `/create/dubbing` are distinct UX entry points but both ultimately call the video-translation generation capability (the workflow route intentionally reuses it).
- `/api/fal` and `/api/inngest` are **not active handlers**: source returns HTTP 410 with messages that Fal callbacks belong to FastAPI and the generation queue moved to Fal. They are retired compatibility endpoints, not duplicate processing paths.
- The older modal flows (`photo-to-video-modal.tsx`, `video-translation-modal.tsx`, `change-video-audio-modal.tsx`) are imported by `components/client-home.tsx`, but no importer of `ClientHome` was found in `frontend/src`. That makes this UI subtree currently orphaned in the inspected route graph; keep it classified as legacy/unreachable unless an external/dynamic import is found.
- The legacy `photoToVideo` action can send `resolution: "1080p"` to `/generations/image-to-video`, while the backend `ImageToVideoRequest` schema accepts only `420p` or `720p`. The action is part of the orphaned modal subtree found above; still reconcile the contract before reusing it.
- Marketing page copy mentions shared team brand kits/pooled credits and developer API/webhooks; the inspected auth/data model has no organization/team entity or public developer API surface. Treat those claims as aspirational/marketing copy, not verified current capabilities.
- No page was identified as a generic placeholder from route source. The account views are vendor UI. Export list action exists but no dedicated export browser page was found.

Roadmap UX goals remain: clear status and next action, honest progress, visible estimate/limits before paid work, helpful loading/empty/error states, responsive accessibility and reduced motion. This static source review does not establish actual browser behavior at every viewport.

## 11. Design system

The imported stylesheet is `frontend/src/styles/globals.css` (imported by the main layout). Product UI uses Tailwind 4 semantic color classes plus custom landing/studio styles. Exact token values below are source values, not a screenshot-measured rendering.

### Verified semantic palette and typography

| Token | Light | Dark (`.dark`, layout default) |
|---|---|---|
| Background / foreground | `#fbfbfa` / `#101010` | `#0a0a0a` / `#f4f4f4` |
| Card / card foreground | `#ffffff` / `#101010` | `#141414` / `#f4f4f4` |
| Popover | `#ffffff` / `#101010` | `#181818` / `#f4f4f4` |
| Primary / primary foreground | `#d72e3c` / white | `#e63946` / white |
| Secondary | `#f1f1ef` / `#101010` | `#181818` / `#f4f4f4` |
| Muted | `#f3f3f1` / `#5f5f5b` | `#111111` / `#a3a3a3` |
| Accent | `#f1f1ef` / `#101010` | `#1a1a1a` / `#f4f4f4` |
| Border/input/ring | `#deded9` / `#d72e3c` | `#292929` / `#e63946` |
| Destructive/success/warning | `#b91c1c` / `#15803d` / `#b45309` | `#e2584f` / `#5cb783` / `#d9a441` |

Sidebar uses its own semantic tokens (light `#f7f7f5`, dark `#0c0c0c`; active primary follows page primary). CSS comment still describes “coffee/bronze/gold” but actual `--gold` is red (`#d72e3c` light, `#e63946` dark); do not copy the stale comment as palette truth. Marketing uses independent warm dark palette: `#11100f` base, cream `#f5f0ec`, muted `#aaa3a0`, coral `#f05a42`; auth light overrides use warm cream. These custom colors are in CSS and are not all represented as Tailwind semantic tokens.

Fonts are loaded in the main layout via `next/font/google`: Bricolage Grotesque for display/headings, Instrument Sans for body, IBM Plex Mono for numeric/data displays. CSS variables are `--font-display`, `--font-sans`, and `--font-mono`; `.font-data` enables tabular numerals. Headings use slightly tight tracking. Some custom marketing rules set small mono eyebrow labels and display sizes explicitly.

### Shape, spacing, elevation and responsive behavior

- Base radius is `0.75rem`; derived radii are sm = base − 4px, md = −2px, lg = base, xl = +4px, 2xl = +8px, 3xl = +12px. Buttons commonly use `rounded-md`; cards/forms use `rounded-lg` through `rounded-2xl`; landing custom controls include 4–10px corners.
- Global border and ring use semantic tokens. Inputs use 1px borders, 9px height (`h-9`, 36px) and 3px focus ring; textareas have a 64px minimum. UI Button default height is 36px; lg 40px, sm 32px, xs 24px. These are actual component dimensions; touch target sizing varies and is not consistently 44px in source.
- Spacing primarily uses Tailwind's default quarter-rem (4px) spacing scale, with explicit custom pixel/rem values in the marketing/editor CSS. Semantic shadows are Tailwind `shadow-xs`/`shadow-sm`; custom cards use dual-tone variables `--neo-shadow-dark/light` and a subtle primary spatial glow. Landing and auth use larger custom dark overlays/shadows. Elevation should remain restrained in studio surfaces.
- App shell uses full viewport height (`h-svh`/`min-h-svh`) with sticky translucent header and sidebar. Main content commonly constrains width to `max-w-2xl`–`max-w-5xl`; project editor expands to full width with small responsive padding.
- Shared Tailwind breakpoints (`sm`, `md`, `lg`) are used throughout. Sidebar is hidden/collapsible on small screens and desktop-visible from `md`. The custom landing/auth styles have explicit breakpoints at 1050/1000, 760/700, 440/420 and 380px, with grids collapsing and nav becoming a menu. Reduced-motion overrides are present for marketing/auth/studio and duration sliders. No screenshot/browsing test was performed.

### Reusable components and patterns

`components/ui/` contains Button (CVA variants default/outline/secondary/ghost/destructive/link; xs/sm/default/lg/icon sizes), Card, Input, Textarea, InputGroup, Select, Checkbox, Switch, Badge, Table, Dialog, Sheet, Dropdown Menu, Popover, Tooltip, Tabs, Breadcrumb, Sidebar, Separator, Skeleton, Alert, Avatar, Progress, Scroll Area and Sonner. Components are based on Radix/Base UI/shadcn patterns; use `cn()` and semantic tokens. Dialog is centered modal with overlay and focus primitives; Sheet is a side/top/bottom sliding drawer with overlay and responsive max width. No dedicated project-wide table/data-grid wrapper was found; screens use the primitive or composed div rows. Forms are primarily feature-specific components under `components/create/` and editor panels under `components/projects/editor/`.

Repeated product patterns include sidebar shell, breadcrumb, page heading + concise helper text, bordered/card sections, semantic status badges, mono data figures, inline notices and toast feedback. Keep icons from Lucide and use Lottie only for selective brand/feedback animation.

### Observed inconsistencies to preserve as findings, not auto-fix

- Landing is a bespoke custom CSS experience while authenticated pages use Tailwind/shadcn tokens; both use shared font variables but have different spacing, radii, colors and motion.
- Main theme is explicitly dark by default; landing has a separate warm-dark treatment and a light theme toggle. Auth page applies bespoke visual styling around vendor AuthView.
- CSS has legacy `.landing-*` rules alongside the current `.vivid-*` landing set and later `.studio-*` dashboard rules. Do not assume every selector remains used; inspect page usage before cleanup.
- Palette comments claim coffee/bronze/gold while actual accent tokens are coral/red. Custom landing is coral. This is a real documentation/code mismatch inside stylesheet.
- Shared primitive sizes are compact (36px default buttons/inputs); some custom landing buttons are 46px or more. Touch-target accessibility should be checked in context rather than assumed.
- Dark theme can be toggled in the app, but exact contrast and focus behavior across all custom/vendor surfaces was not visually tested.

## 11.1 Screenshots and visual reference inventory

No Vivid Gen application screenshots, storybook captures, exported UI mockups or design files were found under `frontend/` or `docs/`. Available Vivid-facing imagery is source artwork, not a screen capture:

| Path | Source use / representation |
|---|---|
| `frontend/public/images/vivid-creator-studio.jpg` | Marketing hero background and auth-page brand/art panel. |
| `frontend/public/images/vivid-creator-collab.jpg` | Marketing collaboration/teams visual (image asset; not a UI capture). |
| `frontend/public/favicon.ico` | Browser icon, not a screen reference. |

Other repository imagery belongs to unrelated documentary/REA/third-party docs or render artifacts; it should not be treated as Vivid UI reference. No assets were opened/modified or generated. Screens that would benefit from a future capture include: dashboard at desktop/mobile and light/dark, Director brief and plan review, text/image generation form with estimate/error state, generation detail during/after completion, project storyboard and editor timeline, project render/export state, credits/checkout states, brand-kit manager, and auth/verification/recovery views. No server was started to capture them.

## 12. Integrations and external services

- **Fal:** primary AI generation queue and callbacks; server-side key only; JWKS signature/replay checking; output imported into S3. Provider economics and live webhook URL require verification.
- **Modal:** Wan worker integration and callback path, HMAC secret; config in backend settings. Runtime, cost estimates, capacity and deployment are not verified.
- **S3/AWS:** private durable source/output media; Boto3 presigned uploads/downloads; Terraform and storage docs exist. Hosted bucket policy, lifecycle, CDN, cleanup and deployment state not verified.
- **Polar:** credit pack checkout, portal and order-paid webhooks in Better Auth; exact product mapping/environment correctness must be checked before transactions.
- **Email/SES:** auth verification/password reset transport; `EMAIL_PROVIDER`, SES region/from/configuration settings. Delivery/domain verification is external.
- **OpenAI-compatible planning:** AI Director calls configured LLM for project plans, with OpenAI API key/base URL/model and optional fallback chain. This is planning, distinct from video inference.
- **Audio:** provider adapters include Fal, ElevenLabs, Chatterbox and Fal Chatterbox; transcription includes OpenAI Whisper. Selectors and credentials in settings; provider availability and cost/rights require configuration checks.
- **Stock/media:** Pexels and Freesound adapters; external asset license/attribution metadata is modeled. API keys and provider agreements are external.
- **Redis/ARQ, FFmpeg:** internal job transport and post-processing; local compose has Redis; container/config provides FFmpeg. Production service availability/monitoring is unverified.
- **Sentry/Prometheus:** optional error reporting and metrics. No deployed dashboards/alerts verified.

## 13. Background jobs and asynchronous processing

Fal queue handles durable AI inference; callbacks report completion/failure. ARQ worker handles app-owned work such as media download/finalization, rendering/FFmpeg, previews and related post-processing. `backend/app/workers/worker.py` is the worker entry point. `backend/app/scheduler/run.py` runs a separate reconciliation/stuck-work sweep and includes leader election. Planning jobs have queued/running lifecycle, stale timeout and bounded attempts. Render/generation/production status is persisted to PostgreSQL. The task DAG and retry/recovery semantics are implemented across orchestration/services but need failure-injection and restart verification.

## 14. Environment and setup

### Local services

Compose file is `backend/docker-compose.yml`: PostgreSQL 16 on host `5432`, Redis 7 on `6379`, API host `8001` → container `8000`, plus worker and scheduler. Frontend package scripts use Next dev on default Next port unless explicitly configured; project instructions specify local frontend `3001`. Verify environment/active port before starting services.

### Verified project commands

From `frontend/`: `npm install`, `npm run dev`, `npm run build`, `npm run start`, `npm run typecheck`, `npm run lint`, `npm run test:unit`, `npm run test:email`, `npm run test:e2e`, `npm run db:generate`, `npm run db:migrate`.

From `backend/`: project config uses pytest and Ruff. Compose starts API/worker/scheduler. Backend README documents `alembic upgrade head` and `uvicorn app.main:app --host 0.0.0.0 --port 8000`; its optional worker command is stale relative to current compose (`python -m app.worker` vs `python -m app.workers.worker`). Prefer compose/current module paths. Verify the actual installed environment before running migrations or services.

### Environment variable names

Backend settings use names derived from `backend/app/core/config.py`, including `APP_ENV`, `API_PREFIX`, `BACKEND_PUBLIC_URL`, `CORS_ALLOW_ORIGINS`, `INTERNAL_API_SECRET`, `DATABASE_URL`, `DATABASE_SCHEMA`, `GENERATION_PROVIDER`, `FAL_KEY`, `FAL_WEBHOOK_URL`, `AWS_REGION`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_S3_BUCKET_NAME`, `REDIS_URL`, `METRICS_TOKEN`, `OPENAI_API_KEY`, `OPENAI_BASE_URL`, `DIRECTOR_MODEL`, `MODAL_TOKEN_ID`, `MODAL_TOKEN_SECRET`, `MODAL_WEBHOOK_SECRET`, `ELEVENLABS_API_KEY`, `CHATTERBOX_TTS_BASE_URL`, `CHATTERBOX_TTS_API_KEY`, `PEXELS_API_KEY`, `FREESOUND_API_KEY`, Polar credit product IDs, and numerous limits/provider tuning settings. Names are listed without values; see config for complete catalog and defaults.

Frontend `src/env.js` includes `DATABASE_URL`, `BACKEND_API_URL`, `BACKEND_INTERNAL_SECRET`, Polar access/server/product/webhook settings, `BETTER_AUTH_SECRET`, `BETTER_AUTH_URL`, `BETTER_AUTH_TRUSTED_ORIGINS`, and SES/email settings. Do not place provider secrets in browser-exposed variables. No secret values are reproduced here.

Setup details beyond package scripts and compose should be checked against current `.env.example` files and environment. Do not run schema push against shared data; use separate migration owners and inspect target before DB operations.

## 15. Testing and quality assurance

- Backend: pytest (`backend/pyproject.toml`), integration marker requires real PostgreSQL/Redis and `TEST_DATABASE_URL`; ffmpeg marker skips when binaries unavailable. Unit, integration, provider, security, media, orchestration and query-count test files exist.
- Frontend: Node test runner scripts for email and unit tests; Playwright E2E config/tests are present; typecheck, lint, build and Prettier check scripts exist.
- Existing tests are evidence of coverage intent, not proof they pass. No tests were run for this reference.
- Roadmap contains dated historical reports: backend pytest `27 passed` and local readiness evidence from earlier work, plus frontend typecheck/build/lint notes. Current working tree and test inventory have since changed; rerun relevant commands before relying on those counts/results.
- Coverage percentage and current known failing tests were not verified.

## 16. Deployment and infrastructure

Local compose includes Postgres/Redis/API/worker/scheduler. `infra/terraform` contains AWS storage setup, IAM policies, provider versions, variables, outputs and adoption/audit docs. This establishes infrastructure code/documentation, not a deployed stack. Production architecture direction is independently scalable API/worker with managed database/cache; no hosted provider/CI/CD deployment was inspected. Monitoring is represented by Prometheus metrics and optional Sentry; production dashboards, alert owners, backups, restore drills, retention and CI/CD status remain unverified.

## 17. Implementation status

| Status | Area | Evidence / caveat |
|---|---|---|
| Implemented in source; local runtime unverified here | Auth UI, backend routers, generation/provider services, project/production/editor models, credit ledger, webhooks, storage, ARQ worker/scheduler, migrations through source `0019` | Route/model/config source inspected; no runtime exercised. |
| Implemented but not fully verified | Project planning and asynchronous planning jobs; editor preview/final render; asset library; audio/media integrations; provider-cost reconciliation | Modules/routes exist; roadmap leaves end-to-end semantics/provider verification open. |
| Partially verified historically | Local migration/runtime/tests | Roadmap reports local Docker migration state `0018` as of Nov 12 and prior test/build results; not rerun. Current source has `0019`. |
| Open release gate | Exactly-once credits, callback behavior, RLS/ownership under production roles, upload/output lifecycle, production provider/payment setup, full creator journey, production monitoring/backups | Marked open in roadmap; no contrary evidence found. |
| Not verified | Hosted production deployment, actual CI/CD, production accounts/config, current test failures, database current head | No access/inspection in this documentation task. |

No feature is labeled “completed and verified” because this task performed source inspection only and did not exercise the system.

### Current development state and handoff (repository evidence as of 2026-11-25)

**Working-tree evidence:** Git reports a broad dirty tree (modified and untracked backend, frontend, tests and roadmap files). This establishes local uncommitted work, but does not identify its author, when it was started, whether it is intentional in-progress work, or whether each feature is complete. Preserve it. Do not treat a file's presence as a merged/released feature.

**Recent source additions visible in this checkout:** Alembic sources `0015_planning_jobs` through `0019_asset_image_key_unique`; backend planning-job model/service/routes and plan normalization; editor timeline/snapshot/render-state services and preview jobs; asset library route/catalog; frontend editor panels and project/production/plan-review components; tests for planning jobs, editor phases, ownership/query behavior, media preflight and render snapshots. This is evidence that planning, production editor/render and asset-library work is represented in source/tests. It is not verification that these tests pass or migrations were applied. The roadmap's last explicit local DB observation is revision `0018` on Nov 12; current DB head is unknown.

**Outstanding priorities from the documented roadmap:** prove P0 credit reserve/settlement/refund behavior under concurrency, retries and callbacks; prove provider callback authentication/deduplication and worker recovery; verify owner checks/RLS and private media lifecycle; then complete P1 end-to-end creator journey and P2 deployment, backup/restore, monitoring and provider economics. These are roadmap gates, not newly tested findings.

**Unresolved decisions/verification:** current local DB migration head; whether all newly added tests and migrations are intended for this working tree; actual deploy/provider/payment configuration; whether advertised team/shared-credit/public-API capabilities are planned or should be removed from marketing; and reachability of older modal components. No execution owner or deadlines are established by the inspected source. Historical roadmap check results are not current evidence.

## 18. Known issues and technical debt

- **High release risk (roadmap gates):** money settlement under retries/concurrency, callback authenticity/deduplication, owner isolation across callbacks/workers/downloads, and private media lifecycle need end-to-end proof before paid production.
- **Workflow completeness:** plan review, scene version retention, cancellation/resume, partial failure and accessible list/detail states are not all verified end to end.
- **Operational gaps:** production monitoring/runbooks, backup/restore, provider cost reconciliation, live pricing/rights and service deployment are unverified.
- **Documentation drift:** backend README says optional worker entry `python -m app.worker`; current compose uses `python -m app.workers.worker`. Frontend README is untouched T3 boilerplate and mentions NextAuth, Drizzle and tRPC, which do not describe current Better Auth/Prisma/FastAPI product architecture. Roadmap local DB observation says revision `0018`; source now contains `0019`, but current DB state is unknown.
- **Retired frontend API handlers:** `/api/fal` and `/api/inngest` explicitly return 410 and state their replacement paths. Avoid reviving them as processing paths without an architectural decision.
- **Test evidence staleness:** historical roadmap test totals and frontend lint notes need rerun against current tree.

This list is evidence-based and intentionally not a complete security/performance audit. No severity beyond release-risk grouping is inferred.

## 19. Architectural and product decisions

| Decision | Evidence / consequence |
|---|---|
| V2 is the only target; do not port V1 Prisma generation tables or `PolarOrder` | Root AGENTS and roadmap. Useful behavior must fit V2 architecture. |
| FastAPI/Alembic own `core`; Next/Prisma own `auth` | Root AGENTS and schema comments. Separate migrations even when sharing DB. |
| Fal queue owns durable inference; Redis/ARQ owns application post-processing | Backend README and roadmap. Avoid a competing AI queue. |
| Scheduler is separate from API process | Compose and scheduler code: avoids duplicate sweeps across API replicas. |
| Credits are an auditable integer ledger with atomic reserve/settle/refund; Polar order ID is purchase idempotency key | Service/model/auth webhook code and roadmap requirements. End-to-end proof remains open. |
| Media resides in private S3; provider temporary URLs are not system of record | Backend README/roadmap. Ownership and lifecycle checks remain gates. |
| Projects can have multiple production runs; project pointer is convenience, production rows are source of truth | `Production` model documentation. |
| Model routing/pricing and provider capability metadata are configurable; no customer promise from stale price snapshot | Settings, catalog code, backend docs, roadmap. |
| Use Pictory as workflow reference, not branding/interface clone | Roadmap product direction. |

No undocumented alternatives/rationales are filled in. Treat decision rationales as provisional where only code comments, rather than ADRs, explain them.

## 20. Roadmap and next steps

### Documented priority

Roadmap prioritizes P0 money/jobs/trust boundaries, then P1 user workflow, then P2 operational readiness/economics. Immediate engineering work should be selected from the unchecked gates in `docs/PRODUCTION_ROADMAP.md`; do not interpret this reference as reordering that plan. Existing editor/asset, provider catalog, performance and launch plans are under `docs/` and `docs/superpowers/`.

### Recommendations (not committed roadmap)

1. Reconcile the actual local DB head with Alembic source `0019` using read-only inspection first.
2. Keep the retired `/api/fal` and `/api/inngest` routes clearly marked for removal or compatibility policy when route cleanup is planned.
3. Update stale backend and frontend README setup/architecture after confirming intended commands.
4. Rerun selected backend/frontend checks and record current results separately from historical roadmap notes.
5. Continue P0 release gates with concurrency, duplicate/out-of-order callbacks, worker restart, ownership, and ledger reconciliation evidence.

Hosted production settings, provider accounts, and deployment access are external inputs for release verification.

## 21. AI agent handoff guide

- Start in this V2 repository. Read root `AGENTS.md`, this reference, `docs/PRODUCTION_ROADMAP.md`, applicable ADRs/plans, then re-check current implementation before changing code.
- Preserve user edits/untracked files, stashes, backups, and local databases. Never use broad restore/reset/clean or stash-pop shortcuts.
- Keep FastAPI/Alembic as owner of `core`; Next/Prisma as owner of `auth`. Never add generation/billing ownership to Prisma or use V1 as implementation target.
- Before DB work, identify target, inspect migration state, take a verified backup, use the correct migration tool, and verify schema. Never reset/drop/overwrite to resolve drift.
- Preserve FastAPI, PostgreSQL, Redis/ARQ, Next.js, Prisma auth, Fal, Modal and S3 design. Add no competing database, queue or provider without demonstrated need.
- Before generation/payment work, trace request → validation/estimate → reservation → provider → callback/worker → settlement → asset/download. Check idempotency, ownership, failure/refund and privacy paths.
- Treat all user-owned records and media as private. Re-check owner authorization inside workers/callbacks/downloads, not only at UI entry.
- Do not expose secrets or user media in logs, docs, errors or browser variables. Do not enable real paid effects until provider config, webhook validation and credit reconciliation are verified.
- Use the existing UI components, labels, reduced-motion/accessibility patterns and backend API helper. Keep user-facing status understandable and costs visible before paid actions.
- Test only V2 services (`frontend:3001`, `backend:8001` per root instructions). Start only the service needed and stop only processes started for the task. Do not run tests unless asked by the current governing instructions; if asked, report exact commands/results.
- Report files/areas changed, commands and results, DB target if applicable, remaining release gates and external inputs. Update roadmap status only with implementation and verification evidence.

### Where to inspect by task

| Task | Start here |
|---|---|
| API routing/contracts | `backend/app/main.py`, `backend/app/routers/`, `backend/app/schemas/` |
| Generation and credits | `routers/generations.py`, `services/generation/`, `services/credits/`, `models/generation.py`, `models/credit.py` |
| Callbacks | `routers/webhooks.py`, `services/providers/fal/webhook.py`, `services/providers/modal/webhook.py`, webhook tests |
| Projects/production/planning | `routers/projects.py`, `routers/productions.py`, `services/planning.py`, `orchestration/`, production models |
| Storage/assets/render | `services/storage/`, `services/editor/`, `services/media/`, `routers/assets_library.py`, uploads/projects routes |
| Auth/billing | `frontend/src/lib/auth.ts`, `frontend/src/lib/backend.ts`, `frontend/src/env.js`, `frontend/prisma/schema.prisma`, backend credits/account routers |
| UI page | matching `frontend/src/app/(main)/...`, `src/actions/`, `src/components/`, shared UI primitives |
| Schema | `backend/alembic/versions/` for `core`; `frontend/prisma/` for `auth` |

## 22. Glossary

| Term | Meaning |
|---|---|
| Asset | User/project media metadata and S3 object reference. |
| ARQ | Redis-backed Python task queue used for app-side post-processing. |
| Core schema | PostgreSQL product data owned by FastAPI/Alembic. |
| Auth schema | PostgreSQL authentication data owned by Next.js/Prisma. |
| Credit reservation | Temporarily setting aside credits before paid provider work; later charged or released/refunded. |
| Director | LLM-backed planning step that proposes storyboard/production structure; distinct from media inference. |
| Generation | One provider-backed image, video, audio or related creation request. |
| Idempotency | Repeating a request/event does not repeat its paid side effect. |
| Plan | Draft/approved production structure and scene/task intent. |
| Production | An execution run for a project, including budget, tasks, dependencies and lifecycle. |
| Project | User-owned creative workspace containing scenes and assets; can have multiple production runs. |
| RLS | PostgreSQL row-level security; must be verified with actual application DB role. |
| Shot | Ordered scene/segment in a project, with prompt, generation and selected version links. |
| Webhook | Provider-originated HTTP event that updates generation/payment state; requires authentication and deduplication. |

## Sources and verification limits

Inspected for this reference: root `AGENTS.md`; `docs/PRODUCTION_ROADMAP.md`; backend compose, README, settings, app factory, dependencies, all router decorators, request/response models, workflow request classes, core schemas, migrations and selected service paths; frontend package scripts, Prisma schema, auth/backend/environment implementation, all page-route wrappers, sidebar, relevant server actions and component imports, `styles/globals.css`, shared UI primitive files, asset references and current Git status. Screenshot inventory searched `frontend/public`, `docs`, and repository visual file paths; image assets not related to Vivid UI were excluded from the Vivid reference list. Existing documentation also includes production readiness, auth/security, editor/asset, storage/email, performance, infrastructure and planning material. These were not all reread in full.

Not verified in this task: live database state (local or hosted), secrets/provider configuration, production behavior, actual API response payloads across all handlers, deployed infrastructure, current test pass/fail state, full design tokens, and complete route-by-route frontend consumption. Use implementation and current runtime as authorities when details matter.
