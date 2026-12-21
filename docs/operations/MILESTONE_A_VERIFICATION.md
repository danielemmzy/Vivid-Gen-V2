# Milestone A verification evidence

Executed on the infrastructure worktree, branch
`feat/devops-production-infrastructure`, with no cloud access.

| Check | Command | Result |
| --- | --- | --- |
| IAM policy JSON parses | `python3 -c "json.load(...)"` on both policy files | pass |
| Production Compose parses | `python3 -c "yaml.safe_load(...)"` | pass — 7 services |
| CI workflow parses | `python3 -c "yaml.safe_load(...)"` | pass — `terraform`, `lint-and-security`; permissions `contents: read` |
| Deploy/backup/restore/preflight shell syntax | `bash -n <script>` | pass — 5 scripts |
| State/plan/tfvars excluded from Git | `.gitignore` review | pass |

## Not executed, and why

| Check | Reason | Where it runs |
| --- | --- | --- |
| `terraform fmt -recursive -check` | Terraform is not installed on this host and installation is out of scope | CI or reviewer workstation |
| `terraform init -backend=false` / `validate` | same | CI |
| TFLint, Trivy IaC, gitleaks, shellcheck | not installed here | CI |
| `docker compose config` | no Docker on this host | CI |
| Any `plan` / `apply` / `import` | needs AWS credentials plus Gate C approval | after approval |

Static validation is not deployment acceptance; no provisioned resource is claimed.
