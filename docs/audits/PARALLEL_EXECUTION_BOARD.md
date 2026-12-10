# Vivid-Gen-V2 Parallel Execution Board

**Integration branch:** `codex/performance-integration-clean`  
**Baseline:** `13d6186f96a1d281ed2c2239fa14399649761b54`  
**Updated:** 2026-12-10 (Africa/Lagos)

This board tracks implementation work only. Kevin's independent acceptance remains separate. No task is marked independently verified by this board.

## Source and limits

- The supplied independent register URL opens without readable content in this environment. The full 19-finding register pasted earlier is available; the newer IDs named in the campaign brief are tracked below but their full acceptance criteria remain unverified until the source register is provided in an accessible form.
- The Stitch mapping currently records 58 artifacts: 1 complete, 27 in progress, 4 backend blocked, 3 product-decision blocked, and 23 excluded from launch. Treat these as the checklist's recorded counts, not fresh artifact inventory or browser acceptance.
- The integration worktree contains unrelated user modifications and untracked files. Workstreams use separate Git worktrees rooted at the same pushed baseline. Do not stage or overwrite work in the main checkout.
- Database-backed verification is serialized against the approved isolated PostgreSQL/Redis environment. No parallel destructive integration suites.

## File ownership and dependency matrix

| Workstream | Owner | Finding / screen family | Owned files (exclusive in this campaign) | Dependencies | Status | Branch / commit | Verification / blocker | Next action |
|---|---|---|---|---|---|---|---|---|
| Alpha | `/root/alpha_recovery` | VG-OPS-002; generation lifecycle, fair recovery scheduling | `backend/app/scheduler/**`, `backend/app/jobs/**` except admin/review; focused scheduler tests only | Existing queue/dispatch contracts; serialized isolated DB suite if needed | IMPLEMENTING | `parallel/alpha-backend-finance` / `5b2177d` | Read expanded acceptance text first; do not change credit/quote interfaces without coordination | Inspect scheduler recovery selection, starvation and fairness; implement one bounded correction with a regression |
| Bravo | `/root/bravo_projects` | Dashboard, projects, navigation; desktop/mobile screen family | `frontend/src/app/(main)/dashboard/**`, `frontend/src/app/(main)/projects/**`, dashboard/project-owned components and tests | Existing API actions and Stitch mapping | IMPLEMENTING | `parallel/bravo-dashboard-projects` / `5b2177d` | Must use actual backend data; no shared components or API client edits without coordination | Map assigned designs to existing routes, implement one complete supported screen family, run focused type/unit checks |
| Charlie | `/root/charlie_preview` | VG-EDT-001; editor preview revision integrity and render progress | Editor preview/render components and the narrow render snapshot/service files identified after baseline inspection; no dashboard or shared billing components | Existing render snapshot/revision contract; no paid exports | IMPLEMENTING | `parallel/charlie-director-editor` / `5b2177d` | Paid full-quality export remains disabled; source tests only until browser network is resolved | Reproduce preview supersession/revision mismatch; add failure-injection test, then fix supported preview behavior |
| Delta | Queue | VG-UI-002/003, VG-MED-001/002/003; generation library, media and Brand Kits | Generation library/detail, upload/media, Brand Kit UI and storage cleanup tests; split by exclusive files before activation | Backend media identity contract; owner quota/product decisions remain unavailable | QUEUED | `parallel/delta-generation-media` | VG-MED-001 is already implemented in baseline commit `b6d2502`; independently review, don't duplicate. No live S3 writes. | Reconcile full findings; select only unimplemented eligible issues |
| Echo | Queue | VG-TST-001/002; isolated browser verification | `backend/docker-compose.test.yml`, `backend/Dockerfile.test*`, `frontend/Dockerfile.test`, Playwright config/setup; no simultaneous edits to these files | Existing isolation proof; browser image/build; Redis 56479 was explicitly approved earlier | QUEUED | `parallel/echo-test-infrastructure` | Do not start/stop/create containers or run migrations beyond existing authorization; keep network internal | Design test-runner service inside internal network and determine safe browser invocation; no weakening isolation |
| Foxtrot | Queue | VG-ADM-001/002/003/004; admin, credits and recovery UI | Admin router, admin/review UI, settlement/correction service and narrowly scoped tests | Alpha owns generation dispatch and credit core interfaces; sequence after Alpha interface note | QUEUED | `parallel/foxtrot-admin-recovery` | Financial reviewer ownership and second-admin correction constraints; don't fabricate evidence | Retrieve expanded finding details and claim exclusive files after Alpha completes |
| Coordinator | Root | Integration, board, Stitch mapping reconciliation and acceptance evidence | This board, integration branch, remediation report, cross-workstream interfaces | Workstream commits, isolated test capacity | IMPLEMENTING | `codex/performance-integration-clean` / `13d6186` | No force push, main merge, deployment or external paid effects | Review all diffs; serialize integrated full tests; update checklist with evidence, then push |

## Acceptance status

| State | Count | Meaning |
|---|---:|---|
| READY / queued for implementation | 3 queued | Assigned implementation scope, not completed functionality |
| IMPLEMENTING | 3 | Active agents are working in independent linked worktrees |
| Correction reported | 0 in this campaign batch | Requires reviewed change and regression evidence |
| Integration ready | 0 | Not yet reviewed against the integration baseline |
| Integrated | 0 | No campaign work integrated after baseline `13d6186` |
| Independently verified | 0 | Only Kevin may set this state |

## Known open inputs

1. Expanded Kevin register contents and acceptance requirements for VG-OPS-002, VG-MED-002/003, VG-ADM-004, VG-EDT-001, and any other added IDs.
2. A browser runner path that preserves the internal-only Docker network and can reach the isolated test frontend.
3. Hosted provider, S3, payment, email, and production behavior remains outside verification scope.
