# Vivid Gen V2 — VPS Engineering Handover

**Purpose:** transfer the current engineering state to the Linux VPS successor. This is not a release approval, deployment instruction, or claim of product completion.

**Repository:** `https://github.com/danielemmzy/Vivid-Gen-V2`  
**Integration branch:** `codex/performance-integration-clean`  
**Integration source snapshot before this handover record:** `dc6c3d7474f01ea8bd65dc4fb7e6caa92629f0d6`  
**Candidate change:** no deployment, merge to `main`, production migration, live payment, provider call, S3 mutation, or infrastructure change was performed for this handover.

## Synchronization result

The integration branch was fetched before synchronization. Its previous remote candidate was `e84f0009a56d323c251d2f83e931ce839841836a`; current implementation and handover-preparation commits were pushed as:

| Commit | Change |
|---|---|
| `019eab057811b916bbd64a1f7a3cdab504596504` | Bind admin provider evidence and accepted recovery to the current provider attempt; preserve pending cancellation after accepted recovery. |
| `dc6c3d7474f01ea8bd65dc4fb7e6caa92629f0d6` | Preserve sanitized configuration, test isolation helpers, project instructions, CI workflow, and approved product/spec plans. |

The remote integration ref matched `dc6c3d7474f01ea8bd65dc4fb7e6caa92629f0d6` after push. The prior correction commit `e84f0009a56d323c251d2f83e931ce839841836a` remains in its history.

The complete saved Stitch source directory is already tracked: 54 `code.html` files, 58 PNGs, and four Markdown files. Its untracked ZIP duplicate was excluded. No design source files were moved, renamed, or removed.

## Branch and worktree reconciliation

Branches whose tips were already ancestors of the integration branch are included there; they were not merged again. The following separately published branches remain available for review and have work not yet accepted into the integration snapshot:

| Remote branch | SHA | Status / reason kept separate |
|---|---|---|
| `codex/performance-integration` | `d3ca5b8782f87b865ec06bcd86638f7d2959c92f` | Preserved an unintegrated generation-attempt query optimization for review; substantial service rewrite, not cherry-picked without full regression verification. |
| `codex/t06-credit-aggregates` | `21fb62cd5547919bad4eb5edf193dbcd84bfcce5` | New projection and polling efficiency work; focused tests pass, but browser verification is outstanding. |
| `parallel/charlie-director-editor` | `045bd19cb4291c16ec6f621440689d0742b69e01` | Director refresh recovery plus preview freshness and keyboard controls; 34 focused frontend tests pass, PostgreSQL preview integration and browser verification remain. |
| `parallel/delta-generation-media` | `e3aaf029a030a0f198c44a3fbc9e7bd3b86ef764` | Includes a WIP generation-detail rename journey. It writes directly to the dedicated Compose database but lacks the mandatory identity preflight and parameterized SQL; do not run until repaired and reviewed. |
| `parallel/charlie-timeline-c3` | `77f66165d50af89e37a3afe08fe10fd81cf068c2` | Keyboard-accessible timeline trimming, already represented in the integration source; kept as historical workstream evidence, not merged twice. |
| `parallel/echo-test-infrastructure` | `30cfe98e89dfdd876bde60321088bd2ab11dd16f` | Browser runner proposals are superseded by the current fail-closed preflight findings; the recorded host-port runner is not accepted as working browser infrastructure. |
| `parallel/foxtrot-brandkits` | `09ffa7a234c314516eddedcc02bf3f909e236c0f` | Brand-kit patch normalization is present in integration source; branch retained as workstream history. |

Other checked remote implementation branches were at their local tracked SHAs and their branch tips are already reachable from integration: `codex/foxtrot-admin-ui` (`09bf108bb19cfef68bd6092252b9b0447cd72e49`), `codex/foxtrot-customer-financial-ui` (`9632a263c15dc5a460a970de36c2a0f90819699f`), `parallel/alpha-backend-finance` (`b3850deef896526b7b584cb62b01009370bba9b4`), `parallel/alpha-recovery-a2` (`7c3e7005d55d5c919b1f55f5d2578399b5c79a9f`), `parallel/bravo-dashboard-projects` (`a2b4b63edf8e945d903e12dacd3bf193d737cd15`), and `parallel/foxtrot-admin-recovery` (`2d1d96b9ed38e67130e03d5604edd91d646e3740`). The local alias `codex/foxtrot-fin005` points to the same `9632a263...` commit already published on the customer-financial UI branch.

Local branch tips also already reachable from integration include `codex/t06-credit-aggregates-clean` (`91989bc437f73eff027f6816880915425e46c685`), `codex/t06-credit-aggregates-rebuild` (`61159e3cc4a06ef7422ffa1971d4c111c6a04ae0`), `codex/t07-assets-editor` (`4f81e4d2926a721e29b212e10b53b888216b52ab`), and `codex/vivid-studio-redesign` (`efb98ddf83a0e94934fd6f331c02e7f974c0fedd`). Local `main` is ten commits ahead of `origin/main` at `0af3b8a96e009b6ad95b81f4a4c5d8ea9b924eb7`; that tip is already an ancestor of integration. `main` was not pushed or changed.

At handover, the root integration worktree contains local untracked material listed below. The Charlie, T06, and Delta source edits were committed and pushed to their own branches. The Delta test is explicitly WIP and must not be treated as a safe browser test or run until its isolation preflight and SQL parameterization are corrected. The Foxtrot brand-kit worktree has only an incomplete `node_modules.foxtrot-incomplete/` folder untracked.

## Engineering status

### Kevin finding register

The [final closure register](VG_FINAL_CLOSURE_REGISTER.md) consolidates all 33 original finding IDs, correction evidence, test boundaries, and next actions. **No finding is independently verified or closed by this handover.** The latest register marks `VG-OPS-001`, `VG-FIN-006`, and `VG-ADM-005/006` **CORRECTION REPORTED**. All remain subject to Kevin's independent acceptance. Every other finding remains open or blocked as specified in that register.

Priority remaining items include:

- Close the browser isolation gap (`VG-TST-001/002`) before authenticated E2E work.
- Continue generation lifecycle recovery, especially Dubbing replay (`VG-FIN-007`) and terminal result adoption (`VG-GEN-002`); retain uncertain outcomes and holds.
- Continue media and render recovery (`VG-EDT-001`, `VG-MED-001–004`) with pinned uploads, bounded output acquisition, recoverable publication, cleanup safety, and actual media evidence.
- Reconcile all workflow controls and states against the saved Stitch matrix; run browser journeys only on the verified isolated instance.
- Keep the server-side quote gate closed until the owner-approved quote contract exists. Do not resume paid production, paid export, or real payment effects by changing only frontend controls.
- Freeze one candidate SHA and have Kevin independently verify the complete evidence set before considering release.

### Customer workflow status

| Workflow | Current source state | Still unverified or blocked |
|---|---|---|
| Sign-in, account and email | Next.js/Better Auth and Prisma auth schema are present. | Hosted email delivery, recovery, production origins/cookies and account deletion/export are not verified. |
| Create project / Director plan | Project and plan-job routes exist; refresh recovery work is available on the Charlie branch. | User-intent replay, free grant, project limits, concurrent submissions and end-to-end browser recovery still require candidate-bound verification. |
| Generation create/detail/library | Owned list/detail, rename, cancel and download paths exist; failed/unpersisted downloads are rejected. | Provider runtime, all callback/retry/cancellation races, stable pagination and browser journeys remain incomplete or unverified. |
| Production / shot generation | The backend quote gate safely blocks affected paid admission without an approved quote. | Quote ownership, expiry, settings binding, price version and atomic reservation need an approved contract and tests before enabling paid admission. |
| Credits and checkout | Balance, transaction and configured package APIs exist. | Currency, actual products, invoicing, live Polar checkout/webhook reconciliation and pricing remain owner/business or provider gates; no checkout was exercised. |
| Uploads and stored assets | Authenticated upload and validated-byte identity paths exist in source. | Live S3 writes, deployed IAM/CORS, media lifecycle and browser upload/preview/download remain unverified. |
| Editor and preview | Basic editor, timeline, preview/render source and editor controls exist; new preview/keyboard safety changes are separately pushed. | PostgreSQL editor integration, actual FFmpeg/media output, current preview delivery and browser interaction are not fully verified. |
| Full-quality export | Export/render code exists, but paid export is unavailable under the current launch gate. | Requires approved quote and entitlement contract plus reliable render and settlement tests. |
| Admin recovery | Review queue and provider observation/resolution routes exist; current-attempt evidence and cancellation preservation were corrected on integration. | Full lock-order, duplicate/late callback, durable retry, admin authorization and browser acceptance remain open. |

## Stitch coverage matrix

The canonical screen-by-screen mapping is [`2026-12-08_STITCH_SCREEN_TO_V2_MAPPING.md`](2026-12-08_STITCH_SCREEN_TO_V2_MAPPING.md), with the historical front/back gap audit at [`STITCH_FRONTEND_BACKEND_GAP_AUDIT.md`](STITCH_FRONTEND_BACKEND_GAP_AUDIT.md). The source directory contains **58 artifacts**: **35 launch-scope** and **23 approved out-of-scope**. The last recorded launch checklist counts are **1 complete, 27 in progress, 4 backend blocked, and 3 owner-decision blocked**. These are saved-documentation statuses, not a fresh review or browser acceptance.

| Screen family | V2 mapping | Handover disposition |
|---|---|---|
| Dashboard, create studio, text/image/video/audio create | `/`, `/create`, and the existing create routes | Adapt existing routes and catalog; verify loading, validation, submit, retry and failure states against API contracts. |
| Generations library and generation detail | `/generations`, `/generations/[id]` | Owned results, search/filter and guarded download are in source. Verify empty/error/unverified states, paging, cancel and download in browser. |
| Projects, storyboard and production budget | `/projects`, `/projects/[id]` | Project/Director/shot flows exist. Paid admission remains blocked without backend quote approval. |
| Editor, preview, render and export | Project editor workflow | Basic editing/preview exists. Validate media bytes and worker/render outcomes; full-quality paid export remains blocked. |
| Credits, billing and account | `/credits`, account routes | Balance/history exists; do not show unsupported invoices, sample prices, or live checkout as operational. |
| Brand kits and asset library | `/brand-kits` and editor library | CRUD/library support is partial; premium unlock, file replacement and team sharing are not established by current APIs. |
| Admin ledger/review, teams, API, telemetry, ingest, workspace settings | Admin review where supported; otherwise no launch route | Do not represent Stitch-only features as working endpoints. Team seats, keys/webhooks, provider dashboards and camera/offline ingest are out of launch scope. |

No Stitch design has independent acceptance. Use saved code/screens as visual references, not proof that the resulting V2 route or backend behavior is complete.

## Tests and execution evidence

| Evidence | Candidate / command | Result and limit |
|---|---|---|
| Admin provider evidence unit tests | `019eab0` and current source; `cd backend; ..\\.venv\\Scripts\\python.exe -m pytest tests/test_admin_provider_outcome_evidence.py -q` | **8 passed**. Source-level unit verification only. |
| Admin provider observation and lock-order regression | `019eab0`; from the isolated API test container: `PYTHONPATH=/tmp/vg-c3:/app pytest -o asyncio_mode=auto -o markers=integration tests/test_admin_provider_outcome_evidence.py tests/integration_recovered/test_admin_provider_observation_recovered.py tests/integration_recovered/test_admin_review_lock_order_recovered.py -q --tb=short` | **32 passed** in the recorded run. PostgreSQL-only for this suite; Redis was not used. This was not rerun after the test assertion formatting-only edit. |
| T06 entitlement/polling | `21fb62c`; `backend/tests/test_entitlement_aggregate_projection.py` and `frontend/src/lib/polling-control.test.ts` | **2 Python + 2 Node tests passed**. Focused unit coverage only; no browser test. |
| Charlie editor controls | `045bd19`; `node --experimental-strip-types --test src/components/projects/editor/keyboard-shortcuts.test.ts src/components/projects/editor/timeline-model.test.ts src/components/projects/editor/timeline-trim.test.ts` | **34 passed**. The PostgreSQL editor integration test was not run. |
| VG-OPS-001 queue handoff | `a8a05cd` as documented in closure register | **67 unit + 11 isolated PostgreSQL/Redis worker tests passed**. Does not establish paid provider, render, or browser behavior. |
| VG-FIN-006 scheduler refund recovery | `e84f000` as documented in closure register | **47 focused unit + 11 isolated PostgreSQL tests passed**. No live provider or storage. |
| Browser E2E | Current integration candidate | **Not run.** The recorded preflight rejected the host browser target because active Docker host-port mappings were absent. |

Do not infer full-suite, runtime, hosted provider, payment, storage or production acceptance from these focused results. The backend, frontend, worker, database and browser need the same frozen candidate SHA for release evidence.

## Linux VPS requirements and setup

### Service and tool versions

- PostgreSQL: `16-alpine` in the local Compose definition; production must use the owner's approved isolated V2 database/service.
- Redis: `7-alpine`; ARQ remains the application worker queue. Fal remains the durable provider inference queue.
- Backend runtime: Python `3.12` (`backend/Dockerfile` uses `python:3.12-slim`), FFmpeg and FFprobe. The current Windows host did not have `ffmpeg`/`ffprobe` on PATH.
- Frontend build: Node `24` in the checked GitHub workflow; `frontend/Dockerfile.test` uses Node `22`. `frontend/package.json` pins npm package manager `npm@11.6.2`.
- Prisma CLI/client: lockfile resolves `6.19.1`; install via `npm ci`, do not upgrade during handover.
- Playwright: lockfile resolves `@playwright/test` `1.65.0`; browser binaries must be installed in the Linux runner image and their runtime identity verified.
- Alembic migration source currently runs through `0027_scheduler_recovery_checkpoint`. Prisma owns the single checked-in auth migration `20260904154554_init_auth` under `frontend/prisma/migrations`.

### Database ownership and migrations

FastAPI/Alembic owns PostgreSQL schema `core`; Next.js/Prisma owns `auth`. They share a V2 database but not migration histories. The migration file inventory is `backend/alembic/versions/0001_...` through `0027_scheduler_recovery_checkpoint.py`. Prior local evidence reported the development database at `0014_widen_varchar32_columns`, with Prisma auth up to date; that observation is older than migrations 0015–0027 and is **not** a statement of the current database or hosted VPS state. No database revision was queried for this handover.

Before migration on Linux, identify the exact database endpoint and role, take and verify a recoverable backup, inspect `alembic current`/`alembic heads` and `npx prisma migrate status`, then apply only the appropriate owner migration (`alembic upgrade head` for `core`, `npx prisma migrate deploy` for `auth`). Do not use `prisma db push`, reset, drop, or replay migrations against an unknown database.

### Environment variable names

Use a secrets manager or root-readable service env files, never Git. The templates are [`backend/.env.example`](../../backend/.env.example) and [`frontend/.env.example`](../../frontend/.env.example). Required names depend on which feature is enabled; do not provide any values from the Windows machine.

- Backend core: `APP_ENV`, `BACKEND_PUBLIC_URL`, `CORS_ALLOW_ORIGINS`, `INTERNAL_API_SECRET`, `DATABASE_URL`, `DATABASE_SCHEMA`, `REDIS_URL`, `GENERATION_PROVIDER`, `GENERATIONS_ENABLED`, `RATE_LIMIT_PER_MINUTE`, `RATE_LIMIT_BURST`.
- Media and worker: `AWS_REGION`, `AWS_ACCESS_KEY_ID` or workload identity, `AWS_SECRET_ACCESS_KEY` only when key-based auth is approved, `AWS_S3_BUCKET_NAME`, `FFMPEG_BIN`, `FFPROBE_BIN`.
- Optional inference/callbacks (remain disabled until verified): `FAL_KEY`, `FAL_WEBHOOK_URL`, `MODAL_TOKEN_ID`, `MODAL_TOKEN_SECRET`, `MODAL_WEBHOOK_SECRET`, `OPENAI_API_KEY`, `OPENAI_BASE_URL`, `DIRECTOR_MODEL`, `DIRECTOR_MAX_TOKENS`, `DIRECTOR_TIMEOUT_SECONDS`, `DIRECTOR_MAX_RETRIES`, `DIRECTOR_FALLBACK_MODELS`.
- Frontend/auth: `DATABASE_URL` (Prisma URL with `auth` schema), `NODE_ENV`, `BACKEND_API_URL`, `BACKEND_INTERNAL_SECRET`, `BETTER_AUTH_SECRET`, `BETTER_AUTH_URL`, `BETTER_AUTH_TRUSTED_ORIGINS`, `EMAIL_PROVIDER`.
- Commercial/email configuration names present in the templates include `POLAR_ACCESS_TOKEN`, `POLAR_SERVER`, `POLAR_WEBHOOK_SECRET`, `POLAR_SMALL_CREDIT_PRODUCT_ID`, `POLAR_MEDIUM_CREDIT_PRODUCT_ID`, `POLAR_LARGE_CREDIT_PRODUCT_ID`, `SES_REGION`, `SES_FROM_EMAIL`, `SES_CONFIGURATION_SET`, and `NEXT_PUBLIC_SMALL_CREDIT_ID`, `NEXT_PUBLIC_MEDIUM_CREDIT_ID`, `NEXT_PUBLIC_LARGE_CREDIT_ID`. Leave paid integrations disabled until credentials, products, callbacks, legal review and ledger reconciliation are approved.

### Installation and startup procedure for the VPS successor

These are handover steps, **not commands executed or a production deployment**:

1. Clone the exact integration branch and record the checked SHA before work: `git clone --branch codex/performance-integration-clean https://github.com/danielemmzy/Vivid-Gen-V2.git`.
2. Use Linux-native secrets and a V2-only PostgreSQL/Redis identity. Do not copy Windows `.env` files, credentials, volumes, or database dumps to the VPS. Do not expose Postgres/Redis publicly.
3. Adapt `backend/docker-compose.yml` for a private Linux deployment before using it; it is a local/dev stack with default `postgres/postgres`, host ports `5432` and `6379`, and is not a production compose file. Preserve distinct API, worker, scheduler and frontend services.
4. Install backend dependencies from `backend/requirements.txt` in Python 3.12; ensure FFmpeg/FFprobe are present. Set the service config and validate `DATABASE_URL`/`REDIS_URL` targets without printing secret values.
5. After a verified backup and migration review, run `alembic upgrade head` from `backend/` against the intended V2 `core` schema. From `frontend/`, run `npm ci`, `npx prisma generate`, and `npx prisma migrate deploy` against only the V2 `auth` schema.
6. Build frontend using `npm run build`. Start the API with `uvicorn app.main:app --host 0.0.0.0 --port 8000`, the worker with `python -m app.workers.worker`, the scheduler with `python -m app.scheduler.run`, and Next.js with `npm run start` (set the intended private service port and proxy/TLS separately).
7. Start only after smoke checks show API, worker, scheduler, Redis and database connected to the same V2 environment, provider effects disabled, safe origins configured and no secret values in logs. A successful process start is not release verification.

Windows-specific assumptions to replace: PowerShell scripts, `.venv\\Scripts\\python.exe`, host `localhost`/`127.0.0.1`, Windows Node binary in `.tools`, Windows browser cache, path separators, and Docker Desktop port forwarding. Use Linux virtualenv paths, Linux Playwright browsers, systemd/approved container orchestration and internal DNS on VPS. The existing isolated-browser design does not currently prove usable host browser access.

## Files intentionally kept outside GitHub

No local files were deleted. Do not copy these automatically to a public remote or VPS:

- `backend/.env` and any frontend `.env*` runtime files are local secret-bearing configuration and stay local. Only the sanitized examples are committed.
- `backend/vividgen-backup.dump` is a local database dump. It was neither opened nor committed. If a VPS transfer is explicitly required, first confirm its database and personal-data scope, then use encrypted owner-approved transfer and verify it out of band.
- `docs/AWS_STORAGE_INFRASTRUCTURE.md`, `docs/SES_EMAIL_INFRASTRUCTURE.md`, and `infra/terraform/` are untracked and include AWS account identifiers, principal/profile details, and findings about local credentials. They were excluded from GitHub pending owner security review and redaction. Do not copy them to the VPS as credentials or apply Terraform.
- `docs/research/`, `docs/performance/N_PLUS_ONE_AUDIT.md`, `backend/scripts/benchmark_presign.py`, `backend/scripts/perf_probe.py`, `backend/scripts/generate_library_originals.py`, and `backend/app/schemas/generation.py.bak-20261023-174954` remain local pending scope/review. Benchmark or asset-generation scripts were not executed.
- `design-references/.../stitch_finops_saas_screen_redesign.zip` duplicates the already tracked 116 extracted artifacts. `vivid-gen-backend.zip` and `vivid-gen-frontend.zip` were not treated as source. All were excluded.
- `.venv/`, `.tools/` (including a Windows Node executable), `.vscode/`, `backend/third_party/`, `rea/` (including a separate Git checkout and dependency folders), `documentary-mefo/`, `freebuff-chat-2026-11-24T04-44-51.976Z.md`, and `frontend/build-diagnostic.log` are local environments, binaries, third-party/research material, unrelated files or generated logs; not committed.
- The Foxtrot brand-kit worktree has `frontend/node_modules.foxtrot-incomplete/` untracked and excluded.

The safe way to share any excluded artifact is to review it in place, remove secrets/personal data where appropriate, and use an owner-approved private transfer. Do not put database dumps, raw `.env`, AWS credentials or media in GitHub.

## Remaining release gates and next action

1. Obtain a candidate-consistent browser runner that proves database, Redis and application identity before browser writes; preserve the current fail-closed behavior. The latest recorded host preflight fails closed because published host ports are not active.
2. Continue the open generation/admin/financial recovery items in the closure register, with isolated PostgreSQL/Redis and inert providers. Do not turn ambiguous external outcomes into duplicate provider calls or automatic refunds.
3. Complete route-by-route Stitch interaction/state verification and compare actual response schemas with UI copy; the 58-row reference mapping is source coverage, not runtime acceptance.
4. Have the owner resolve any remaining contract inputs listed in `docs/audits/VG_FINAL_CLOSURE_REGISTER.md` and product decision/spec documents before enabling paid features.
5. Freeze a single SHA, run API, worker, financial, media, frontend and browser checks against it, and give Kevin that exact candidate and evidence. Only Kevin can change finding status to independently verified.

**Successor entry point:** branch `codex/performance-integration-clean`; begin from the exact remote SHA reported in the synchronization message and this document. The current integration source, specs, safety helpers, tests, Stitch artifacts and closure register are on GitHub. The files listed above are the only identified potentially useful materials intentionally kept local; none were deleted. This remains an engineering transfer, not project completion.
