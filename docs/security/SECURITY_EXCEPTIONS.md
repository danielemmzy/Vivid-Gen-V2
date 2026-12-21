# Security scan findings and owner decisions

Security job: **green** — run
https://github.com/danielemmzy/Vivid-Gen-V2/actions/runs/50793769393
(jobs: terraform, tflint, trivy, secrets, shell-and-compose all `success`).

Two exceptions are active. Both were **re-examined** when their previous expiry
(2026-06-30) passed on 2026-12-21 — not silently renewed. CI now fails on an
expired or undated exception.

## Decision A — SSE-S3 vs customer-managed KMS (AWS-0132)

| Field | Value |
| --- | --- |
| Resources | `module.media_storage` bucket (`aws_s3_bucket_server_side_encryption_configuration.media`) and the state bucket in `bootstrap/main.tf` |
| Risk | With SSE-S3, anyone holding `s3:GetObject` reads objects without a separate key policy; a CMK enables key-level revocation and an auditable key grant |
| Existing controls | Public access fully blocked; `BucketOwnerEnforced` (ACLs off); TLS-only bucket policy; runtime IAM is prefix-scoped with no IAM rights; state bucket has `prevent_destroy` and versioning |
| Proposed remediation | CMK + `kms:Decrypt`/`GenerateDataKey` scoped per bucket via key policy |
| Verified/estimated cost | **Estimated**, not verified: ~$1/month per CMK plus ~$0.03 per 10k requests (S3 SSE-KMS request charges on every PUT/GET) |
| Residual risk if deferred | An over-broad `s3:GetObject` grant (a future policy mistake) exposes media without key-level containment. No cross-account exposure exists today |
| Recommended for launch | **Defer** (exception), because no customer data is public and runtime access is already minimal |
| Exception scope | AWS-0132, paths `bootstrap/main.tf` and `modules/media-storage/main.tf`, expiry **2027-03-31** |
| Reconsider immediately if | media is ever served from a bucket with a broader policy, a second application gains read access, or a compliance regime requires CMK |

## Decision B — CloudFront without WAF (AWS-0011 ×2)

| Field | Value |
| --- | --- |
| Resource | `module.media_delivery.aws_cloudfront_distribution.media` |
| Risk | No managed rule set / rate limiting at the edge; volumetric attacks are absorbed only by CloudFront's own capacity |
| Existing controls | The distribution serves only **uncached, short-lived signed object URLs** to authenticated owners; no HTML, no session cookies, no write path; TTL 0 so a leaked URL cannot be served from cache |
| Proposed remediation | AWS WAF web ACL with managed rule groups + rate-based rule |
| Verified/estimated cost | **Estimated**: WAF from ~$5/month per ACL + ~$1/rule + $0.60 per million requests |
| Residual risk if deferred | Request floods cost CloudFront/S3 egress rather than compromise data; no application surface is exposed |
| Recommended for launch | **Defer** (exception) until the distribution serves any HTML or session-bearing response |
| Verification added | Viewer authorization is now enforced by a **required** `trusted_key_groups` binding, so WAF would add request filtering rather than access control. See `docs/security/MEDIA_AUTHORIZATION.md` (live refusals pending Milestone C) |
| Exception scope | AWS-0011, path `modules/media-delivery/main.tf`, expiry **2027-03-31** |
| Reconsider immediately if | CloudFront is used for anything other than signed object delivery, or egress cost becomes material |

## Owner action requested

Approve (or reject) *two specific deferrals with the stated expiry* — nothing else.
No paid AWS control is enabled by this document, and no scanner threshold was lowered.
