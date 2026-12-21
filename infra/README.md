# Vivid-Gen V2 infrastructure (Milestone A)

Status: **source only**. Nothing in this directory has been applied, imported or
deployed. Live-resource mutation is gated behind independent review (Gate A).

## Which file does what (beginner walkthrough)

**Which file tells Terraform where to go?**
`infra/terraform/environments/<env>/backend.tf` (with a `backend.hcl` you create
yourself from the bootstrap outputs). It names the state bucket and key, so
Terraform knows *which* state it is editing. If it pointed at the production key
by accident, a practice session would edit production's infrastructure record.
Proof available today: the file is version-controlled and contains **no**
bucket/key (they arrive at init time), so it cannot silently target a live state.
Risk it prevents: two environments sharing one state file.

**Which says what to set up?**
`infra/terraform/environments/<env>/main.tf` plus the modules it calls
(`modules/media-storage`, `modules/media-delivery`, `modules/runtime-identity`).
Practice and production call the *same* modules with different inputs, so the two
environments cannot drift into different shapes. Risk it prevents: hand-built,
divergent environments.

**Where does it save the receipt?**
Terraform writes state itself to the S3 bucket created by
`infra/terraform/bootstrap/main.tf` (encrypted, versioned, public access blocked,
S3-native locking). State is the receipt for what exists. You never hand-edit it
and never commit it (`.gitignore` already excludes `*.tfstate`, plans and
`terraform.tfvars`). Risk it prevents: an untracked change or a lost record of
what was deployed.

**What stops practice from touching production?**
Three independent things, because a folder name is not a boundary:
1. `terraform_data.environment_guard` in each root refuses to plan unless
   `aws_caller_identity` matches `expected_account_id`; the staging root also
   refuses if the caller *is* the production account
   (`forbidden_production_account_id`).
2. Separate state keys (`vividgen/staging/...` vs `vividgen/production/...`) with
   credentials scoped to one state prefix — a practice credential cannot write the
   production key.
3. Distinct bucket and IAM user names per environment, and the practice variables
   reject the customer bucket name outright.
Risk it prevents: a practice run creating, changing or destroying customer media.

Planned only (not proven yet): the production root also requires
`production_change_approved = true`, which must come from an approved change
record.

## Layout

```
infra/terraform/bootstrap/           state bucket only (apply once, admin identity)
infra/terraform/modules/             media-storage, media-delivery, runtime-identity
infra/terraform/environments/        staging (practice) and production roots
infra/terraform/policies/            provisioner + read-only audit IAM documents
infra/terraform/ADOPTION.md          existing-bucket import plan (no action taken)
infra/docker/compose.production.yml  7 services, no published DB/Redis port
infra/scripts/                       preflight, deploy, rollback, backup, restore
.github/workflows/infrastructure-ci.yml   source validation only (no AWS auth)
docs/architecture/INFRASTRUCTURE.md  diagrams and boundaries
```

## What is verified vs planned

| Item | Disposition |
| --- | --- |
| Directory/module/variable structure | Implemented |
| JSON/YAML/shell validation | Statically validated (see `docs/operations/MILESTONE_A_VERIFICATION.md`) |
| `terraform fmt` / `validate` / TFLint / Trivy | **Not executed** — no Terraform tooling on this host and installation is out of scope |
| State bucket, bucket adoption, CloudFront, IAM | Planned; requires approval |
| Compose stack, migrations, rollback, restore | Awaiting disposable execution (Milestone B) |

## Safety

Do not run `terraform apply`, `terraform import`, `terraform state` migrations or
the deploy scripts on the shared VPS. The compose file has no
`restart`/`apply` relationship to the acceptance lane
(`backend/docker-compose.test.yml`) and must not replace it.
