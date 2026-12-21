variable "environment" {
  description = "Environment identity written into tags, state key and resource names."
  type        = string
  default     = "production"

  validation {
    condition     = var.environment == "production"
    error_message = "This root is the production environment; environment must be production."
  }
}

variable "aws_region" {
  description = "Deployment region for this environment."
  type        = string
  default     = "us-east-1"
}

variable "expected_account_id" {
  description = "AWS account approved for production. Any other account fails the plan."
  type        = string
  validation {
    condition     = can(regex("^[0-9]{12}$", var.expected_account_id))
    error_message = "expected_account_id must be a 12-digit AWS account id."
  }
}

variable "production_change_approved" {
  description = "Explicit approval flag. Production plans are refused until an approved change record sets this (via TF_VAR_production_change_approved or tfvars)."
  type        = bool
  default     = false
}

variable "media_bucket_name" {
  description = "Existing customer media bucket to adopt by import (see ../../ADOPTION.md). Never recreated here."
  type        = string
  validation {
    condition     = length(var.media_bucket_name) > 0
    error_message = "media_bucket_name is required."
  }
}

variable "cors_allowed_origins" {
  description = "Origins allowed to upload directly from the browser in this environment."
  type        = list(string)
  default     = ["https://vividgen.invalid"]
}

variable "cloudfront_key_group_id" {
  description = "CloudFront key group that signs customer media URLs. No distribution is created without it, so viewer authorisation cannot be dropped by accident."
  type        = string
  validation {
    condition     = can(regex("^[a-f0-9-]{36}$", var.cloudfront_key_group_id))
    error_message = "cloudfront_key_group_id must be a CloudFront key group id (UUID)."
  }
}

variable "acm_certificate_arn" {
  description = "Optional ACM certificate for custom aliases."
  type        = string
  default     = null
}

variable "logging_bucket_domain_name" {
  description = "Optional S3 access-log bucket domain name."
  type        = string
  default     = ""
}

variable "tags" {
  description = "Common tags."
  type        = map(string)
  default = {
    Project   = "vivid-gen"
    ManagedBy = "terraform"
    Owner     = "platform"
  }
}
