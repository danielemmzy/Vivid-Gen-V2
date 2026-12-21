# Private media authorization (source-level proof; live checks pending Milestone C)

## The defect this closes

CloudFront OAC proves the *origin* trusts this distribution. It does not
authorise a *viewer*. With OAC and no viewer trust, anyone who learns an object
path could fetch a private customer object straight through CloudFront, because
the origin-read policy covers the whole bucket.

## Corrected configuration

| Control | Where | Effect |
| --- | --- | --- |
| `trusted_key_groups = [var.trusted_key_group_id]` on the default cache behaviour | `modules/media-delivery/main.tf` | CloudFront rejects **unsigned, invalid and expired** signed URLs at the edge |
| `trusted_key_group_id` is a **required** input (UUID validated), and each environment root requires `cloudfront_key_group_id` | `modules/media-delivery/variables.tf`, `environments/*/variables.tf` | a distribution cannot be created without viewer authorization |
| `cache_policy_id = Managed-CachingDisabled`, `query_string = true` | same file | signed parameters are never cached, so one viewer's authorization cannot be replayed for another |
| OAC + bucket policy `AWS:SourceArn` | environment root | direct S3 access from outside CloudFront is denied |
| Application ownership checks + 30-day trash rules | application (unchanged) | a valid signature for customer A still cannot read customer B's key |

## Verification matrix

| Requirement | How it is proven | Status |
| --- | --- | --- |
| Unsigned media request refused | live `curl` against the distribution for a known key | **pending Milestone C** (needs a distribution) |
| Invalid signature refused | live `curl` with a tampered `Signature=` | **pending Milestone C** |
| Expired signature refused | live `curl` after `Expires` passes | **pending Milestone C** |
| Authorized signed delivery works | application-issued signed URL returns 200 | **pending Milestone C** |
| Cross-customer authorization preserved | customer B's session cannot obtain a signed URL for A's key | application-level test (functional lane), unchanged |
| Direct origin access prevented | `curl` to the S3 endpoint for the object returns 403 | **pending Milestone C** |

Source-level, statically validated: the configuration above is the mechanism that
produces those behaviours, and no cache behaviour exists that omits
`trusted_key_groups`. I have **not** created a distribution, so I do not claim any
of the live refusals.

## Integration note (outside this milestone)

The application currently issues **S3 presigned URLs**. CloudFront with OAC cannot
validate an S3 presigned signature, so the production switch to CloudFront signed
URLs (key group private key held by the application) is a required Milestone B
item before the distribution fronts private objects. Until that switch is made,
CloudFront must not be enabled for customer media; the bucket stays unpublishable
through it because viewer authorization is required but no key group exists yet.
