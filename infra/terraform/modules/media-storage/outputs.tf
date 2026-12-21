output "bucket_name" {
  description = "Adopted media bucket name."
  value       = var.bucket_name
}

output "bucket_arn" {
  description = "ARN used by IAM and CloudFront references."
  value       = data.aws_s3_bucket.media.arn
}

output "bucket_regional_domain_name" {
  description = "Regional endpoint passed to the delivery module as the private origin."
  value       = data.aws_s3_bucket.media.bucket_regional_domain_name
}
