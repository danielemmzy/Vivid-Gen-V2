# Environment isolation: what actually stops practice touching production

A directory name, a state key and a Compose project name are **not** security
boundaries. Isolation here rests on three independent controls plus a guard, and
this document states exactly which one blocks which operation.

## Controls

1. **Caller-account guard** (code-level, fails the plan)
   `environments/staging/main.tf` → `terraform_data.environment_guard`:
   * precondition 1 — `aws_caller_identity.account_id == var.expected_account_id`;
   * precondition 2 — the caller is **not** `var.forbidden_production_account_id`.
   The production root additionally requires `production_change_approved = true`.

2. **Separate state keys** — `vividgen/staging/terraform.tfstate` vs
   `vividgen/production/terraform.tfstate`, both supplied at init time via an
   uncommitted `backend.hcl`.

3. **Credential authority** — each environment is planned with a role/user whose
   policy scopes the state bucket **by key prefix** (statement below). A practice
   credential therefore cannot read, write, lock or delete the production state
   object even if pointed at the right bucket.

4. **Distinct resource names** — `vividgen-media-staging` vs
   `vividgen-media-<prod>`, plus a variable validation that refuses the customer
   bucket name in the practice root.

## Exact policy statement (practice/CI identity)

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "PracticeStateOnly",
      "Effect": "Allow",
      "Action": ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"],
      "Resource": "arn:aws:s3:::REPLACE_STATE_BUCKET/vividgen/staging/terraform.tfstate"
    },
    {
      "Sid": "PracticeStateListAndLockFile",
      "Effect": "Allow",
      "Action": ["s3:ListBucket", "s3:GetBucketLocation"],
      "Resource": "arn:aws:s3:::REPLACE_STATE_BUCKET",
      "Condition": { "StringLike": { "s3:prefix": ["vividgen/staging/*"] } }
    },
    {
      "Sid": "PracticeMediaOnly",
      "Effect": "Allow",
      "Action": [
        "s3:GetBucketLocation", "s3:GetBucketPolicy", "s3:PutBucketPolicy",
        "s3:GetBucketVersioning", "s3:PutBucketVersioning",
        "s3:GetEncryptionConfiguration", "s3:PutEncryptionConfiguration",
        "s3:GetBucketPublicAccessBlock", "s3:PutBucketPublicAccessBlock",
        "s3:GetBucketOwnershipControls", "s3:PutBucketOwnershipControls",
        "s3:GetBucketCORS", "s3:PutBucketCORS",
        "s3:GetLifecycleConfiguration", "s3:PutLifecycleConfiguration"
      ],
      "Resource": "arn:aws:s3:::vividgen-media-staging-*"
    },
    {
      "Sid": "DenyAnyProductionStateOrMedia",
      "Effect": "Deny",
      "Action": "s3:*",
      "Resource": [
        "arn:aws:s3:::REPLACE_STATE_BUCKET/vividgen/production/*",
        "arn:aws:s3:::REPLACE_STATE_BUCKET/vividgen/production/terraform.tfstate.tflock",
        "arn:aws:s3:::vivid-gen-assets",
        "arn:aws:s3:::vivid-gen-assets/*"
      ]
    }
  ]
}
```

The explicit `Deny` matters: it survives a future broad `Allow` being attached to
the same principal, which is the usual way environment isolation erodes.

## Operation matrix (practice credential)

| Operation | Target | Result | Enforced by |
| --- | --- | --- | --- |
| Read practice state | `…/vividgen/staging/terraform.tfstate` | allowed | PracticeStateOnly |
| Write practice state | same | allowed | PracticeStateOnly |
| Acquire practice lock | `…/staging/terraform.tfstate.tflock` | allowed | PracticeStateListAndLockFile |
| **Read production state** | `…/vividgen/production/…` | **denied** | DenyAnyProductionStateOrMedia |
| **Write production state** | same | **denied** | DenyAnyProductionStateOrMedia |
| **Acquire production lock** | `…/production/terraform.tfstate.tflock` | **denied** | DenyAnyProductionStateOrMedia |
| **Delete production state** | same | **denied** | DenyAnyProductionStateOrMedia |
| **Modify production media** | `vivid-gen-assets` / `:*` | **denied** | DenyAnyProductionStateOrMedia |
| Modify practice media settings | `vividgen-media-staging-*` | allowed | PracticeMediaOnly |
| Read customer media objects | `vivid-gen-assets/*` | **denied** | no Allow; explicit Deny |
| Plan in the production account | any | **refused** | staging guard precondition 2 |

## Verification status

| Claim | Evidence | Status |
| --- | --- | --- |
| Guards exist in both roots | source review of `environments/*/main.tf` | **statically validated** |
| Policy statements are the intended ones | this document + `policies/*.json` (JSON validated) | **statically validated** |
| AWS actually denies the listed operations | requires `terraform plan`/`aws iam simulate-principal-policy` with real credentials | **not executed — needs AWS read access (Gate C)** |
| Separate SES account preserved | documented history; untouched | **preserved, not re-verified** |

Local JSON parsing does not prove enforcement. `iam:SimulatePrincipalPolicy` runs
are the first check in Milestone C, and the practice-credential negative test
(attempting a production state read) is the second.
