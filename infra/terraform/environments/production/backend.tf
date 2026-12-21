# Remote state for the PRODUCTION environment.
#
# The bucket/key pair is supplied at init time from a file that is never
# committed (`-backend-config=backend.hcl`, see bootstrap outputs). Initialise with
# `terraform init -backend-config=backend.hcl` and verify the reported backend
# key points at vividgen/production/terraform.tfstate before any plan.
terraform {
  backend "s3" {
    encrypt      = true
    use_lockfile = true # S3-native locking (Terraform >= 1.10); no DynamoDB table
  }
}
