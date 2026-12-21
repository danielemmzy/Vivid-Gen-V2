output "user_name" {
  description = "Runtime IAM user name."
  value       = aws_iam_user.runtime.name
}

output "user_arn" {
  description = "Runtime IAM user ARN, for audit readbacks."
  value       = aws_iam_user.runtime.arn
}

output "policy_arn" {
  description = "Attached least-privilege policy ARN."
  value       = aws_iam_policy.runtime.arn
}

output "access_key_id" {
  description = "Access key id when create_access_key is enabled. The secret is sensitive and must go straight into the runtime credential store."
  value       = var.create_access_key ? aws_iam_access_key.runtime[0].id : null
}

output "access_key_secret" {
  description = "Access key secret when enabled. Never commit or log this value."
  value       = var.create_access_key ? aws_iam_access_key.runtime[0].secret : null
  sensitive   = true
}
