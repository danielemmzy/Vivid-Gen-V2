output "state_bucket" {
  description = "Bucket that stores every environment's Terraform state."
  value       = aws_s3_bucket.state.id
}

output "state_bucket_arn" {
  description = "ARN of the state bucket, for scoping the state-access policy."
  value       = aws_s3_bucket.state.arn
}

output "backend_config_staging" {
  description = "Paste into environments/staging/backend.hcl (never commit that file)."
  value       = "bucket = \"${aws_s3_bucket.state.id}\"\nkey = \"vividgen/staging/terraform.tfstate\"\nregion = \"${var.aws_region}\"\nuse_lockfile = true\nencrypt = true"
}

output "backend_config_production" {
  description = "Paste into environments/production/backend.hcl (never commit that file)."
  value       = "bucket = \"${aws_s3_bucket.state.id}\"\nkey = \"vividgen/production/terraform.tfstate\"\nregion = \"${var.aws_region}\"\nuse_lockfile = true\nencrypt = true"
}

output "account_id" {
  description = "Account that owns the state bucket (guard evidence)."
  value       = data.aws_caller_identity.current.account_id
}
