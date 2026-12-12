# Package D4 — Validated Upload Identity Consumers

**Scope:** Backend consumers of user-supplied media keys, including generation inputs, project assets, editor timelines, workflow sources, render manifests, download signing, and cleanup. This is source and isolated-test evidence; it is not a live S3 or production verification.

## Identity contract

`POST /uploads/presign` records a temporary reservation at `uploads/{user}/direct/{purpose}/…` (`backend/app/routers/uploads.py:164–219`). `POST /uploads/complete` validates the downloaded bytes and content, copies them to a digest-named `verified` key, checks the copied size and digest, then stores the verified key and original staging key on the upload record (`backend/app/routers/uploads.py:222–320`). `validated_upload_key` defines the canonical verified key (`backend/app/services/storage/upload_records.py:13–21`).

`require_validated_direct_uploads` rejects raw staging keys, untracked keys, expired reservations, and records without validated/attached status; it optionally fences attachment to one project (`backend/app/services/storage/upload_records.py:24–72`).

## Consumer map

| Consumer | Identity/authorization path | Finding |
| --- | --- | --- |
| Image/audio generation inputs | `GenerationService` checks and attaches direct/verified upload keys before reservation (`backend/app/services/generation/service.py:419–428`). Provider dispatch signs only keys persisted on the owned generation (`:1391–1418`). | Verified direct uploads required. |
| Character reference images | Owned project check, then validated upload check and attachment to that project (`backend/app/routers/projects.py:272–278`). Character read signs stored reference keys from the project-owned character (`:198–211`). | Verified direct uploads required. |
| Podcast audio | Route validates and attaches the upload before `build_plan_inputs` downloads it (`backend/app/routers/workflows.py:143–153`; `backend/app/workflows/podcast.py:29–48`). | Verified direct uploads required. |
| Presentation source | Route validates the PPTX before extraction and attaches it (`backend/app/routers/workflows.py:155–170`; `backend/app/workflows/presentation.py:37–72`). Embedded images are backend-created references. | Verified direct upload for source; generated reference images are trusted server outputs. |
| Shorts source | Route accepts either the user's generated media or the `shortsSource` upload namespace; upload keys pass validation and project attachment first (`backend/app/routers/workflows.py:173–217`; `backend/app/workflows/shorts.py:43–56`). | Verified direct uploads or user-owned generated output. |
| Director plan references / voice sample | Plan validator checks user ownership and runs the validated-upload guard over scene references, source assets, character references, and voice reference audio (`backend/app/orchestration/plan_validator.py:159–195, 265`). | Verified direct uploads required for tracked direct/verified namespaces. URL and PPTX extracted references are server-created objects. |
| Project audio/image assets and editor clips | Asset registration requires owned project, validated upload identity, matching verified MIME type, storage existence and size (`backend/app/routers/projects.py:903–1029`). Editor render resolves asset IDs back to an asset belonging to the production's project and user (`backend/app/orchestration/render_manifest_builder.py:496–575`). | Fixed to reject raw direct staging keys before they can become renderable assets. |
| Render manifests | Generated scene outputs are copied into project assets from completed generation rows (`backend/app/orchestration/render_manifest_builder.py:140–170`). Timeline assets resolve through project-owned asset IDs; audio and image tracks use the resolved persisted keys (`:696–778`). | No request-supplied staging key is accepted at manifest resolution. Brand Kit media was outside this package's implementation scope. |
| Editor preview/download signing | Project asset previews sign `Asset.s3_key` only after asset list ownership checks (`backend/app/services/editor/snapshot.py:193–205`; `backend/app/routers/projects.py:858–900`). Saved-file downloads resolve an available `StoredFile` owned by the caller (`backend/app/routers/uploads.py:99–114`). | Record-bound signing. |
| Generic media signing | `/media/presign-download` checks the caller's namespace (`backend/app/routers/media.py:55–76`). | Fixed to run the validated-upload guard for direct and verified upload namespaces. Non-owned prefixes still fail closed. |
| Expired temporary upload cleanup | Cleanup validates owned purpose prefixes and canonical verified identity, checks references, serializes against attachment, and retains uncertain deletion for retry (`backend/app/jobs/cleanup.py:215–330`). | D3 identity and cleanup protections remain in place. |

## Corrections in D4

- `backend/app/routers/media.py`: apply configured input/output prefixes and require a valid upload record before signing any direct/verified upload key. This closes the generic signing bypass for mutable staging objects.
- `backend/app/routers/projects.py`: validate direct/verified identity before registering editor audio/image as a project asset. This prevents a legacy or malformed tracked staging row from becoming an editor asset.
- Focused regression coverage in `backend/tests/integration/test_ownership_boundaries.py` and `backend/tests/integration/test_editor_phase1.py` rejects unvalidated staging while allowing a canonical verified upload and existing generated-media behavior.

## Remaining assumptions and limits

- No live S3 operations were performed. Upload validation and storage checks were inspected; test behavior used the isolated database and route-level fakes.
- S3 key naming alone does not make a verified object immutable. The bucket/IAM configuration must prevent user-facing presign permissions from writing to `verified/`, restrict writes there to the validation service role, and prevent that role or other principals from overwriting a validated key after its digest is recorded. Those bucket policies and runtime roles were not verifiable from this repository.
- The generic media route still signs keys in other user-owned upload subpaths for compatibility. Direct and verified paths are checked against `TemporaryUpload`; other legacy/import paths rely on their own record and ownership flows. A full legacy-key migration policy was not part of D4.
- Brand Kit upload and signing paths were intentionally excluded by the package boundary; they need their own focused audit before relying on this report as complete for Brand Kit media.
- This report establishes source-path analysis plus the focused isolated tests only. It does not establish provider, S3 IAM, or production acceptance.
