output "distribution_id" {
  description = "CloudFront distribution id."
  value       = aws_cloudfront_distribution.media.id
}

output "distribution_domain_name" {
  description = "Delivery hostname the frontend uses for authorised media."
  value       = aws_cloudfront_distribution.media.domain_name
}

output "distribution_arn" {
  description = "ARN used for monitoring and policy scoping."
  value       = aws_cloudfront_distribution.media.arn
}
