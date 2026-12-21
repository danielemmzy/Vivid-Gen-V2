output "environment" {
  description = "Environment this state describes."
  value       = var.environment
}

output "account_id" {
  description = "Account the plan actually runs against (guard evidence)."
  value       = data.aws_caller_identity.current.account_id
}

output "media_bucket" {
  description = "Adopted media bucket name."
  value       = module.media_storage.bucket_name
}

output "media_distribution_domain" {
  description = "CloudFront hostname for authorised media delivery."
  value       = module.media_delivery.distribution_domain_name
}

output "runtime_user_name" {
  description = "IAM user the application runtime authenticates as."
  value       = module.runtime_identity.user_name
}

output "runtime_policy_arn" {
  description = "Attached least-privilege policy."
  value       = module.runtime_identity.policy_arn
}
