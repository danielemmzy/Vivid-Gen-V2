# Existing AWS resource adoption (no live action taken)

Historical record (docs/PRODUCTION_ROADMAP.md, 2026-11-13 → 2026-11-16) shows a
Terraform plan that would **create** `aws_s3_bucket.media` for a bucket that
already holds customer media. That plan must never be applied: applying it either
fails or invites replacement of live customer data.

## Inventory (documented, not re-verified in this milestone)

| Resource | Identity | Account | Region | Terraform address | Action required |
| --- | --- | --- | --- | --- | --- |
| Media bucket | `vivid-gen-assets` | media account (`039077527990` per roadmap) | us-east-1 | `module.media_storage` (data source) + `aws_s3_bucket_policy.media` | **Import** the bucket's configuration resources; never create the bucket |
| Media objects | `uploads/`, `generations/`, `previews/`, `library/` | same | us-east-1 | not managed | leave in place; application trash rules remain authoritative |
| CloudFront distribution | none existed at audit time | same | global | `module.media_delivery` | **Create** (new) — no customer data risk |
| Runtime IAM user | `vividgen-media-app` | same | global | `module.runtime_identity` | **Import** the user, policy and attachment |
| SES sender | `vivid-gen-ses-sender` | separate SES account (`653865282177`) | us-east-1 | not in this root | keep the account boundary; no Terraform until approved |

Unknowns that block a real import (all `AccessDenied` to every available
identity during the audit): bucket versioning, encryption, public-access block,
ownership controls, CORS, lifecycle, policy and tags. Those reads require the
read-only grant in `policies/audit-readonly-policy.json`.

## Adoption procedure (for approval, not yet executed)

1. Create/obtain a read-only audit identity using
   `policies/audit-readonly-policy.json`; capture every bucket configuration read
   and store the output as candidate-bound evidence.
2. Populate the currently-unknown values into the module inputs so the plan is a
   no-op for existing settings.
3. Import, one resource per command, using `-var-file` with the real bucket name:
   `aws_s3_bucket`, `aws_s3_bucket_public_access_block`,
   `aws_s3_bucket_ownership_controls`,
   `aws_s3_bucket_server_side_encryption_configuration`,
   `aws_s3_bucket_versioning`, `aws_s3_bucket_lifecycle_configuration`,
   `aws_s3_bucket_cors_configuration`, `aws_s3_bucket_policy`,
   plus the existing IAM user/policy/attachment.
4. Re-plan and require `0 to add, 0 to change, 0 to destroy` **except** the
   deliberately new CloudFront resources.
5. Any plan proposing replacement or destruction of the bucket or its objects is
   a stop condition: do not apply, escalate to the owner.

## Risk classification

| Change | Risk | Approval |
| --- | --- | --- |
| Import existing bucket configuration | low (no data movement) | owner + reviewer |
| Create CloudFront + OAC | low (new resources, cost only) | owner |
| Modify bucket CORS / lifecycle / policy | **medium**: affects live uploads and delivery | explicit owner approval with rollback plan |
| Replace or destroy the bucket | **critical** | forbidden by this plan |
| Import SES identity across accounts | high (account boundary) | separate approval, out of scope |

## Practice (staging) proof to run in Milestone B

With a fake video and the practice identity:

* the designated practice user can read the object;
* a second, unauthorised principal cannot;
* the practice runtime credential cannot read the customer bucket (different
  account/bucket and a distinct `vividgen-media-staging` user).

This proves the customer/production boundary rather than assuming it.
