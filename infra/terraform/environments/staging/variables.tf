variable "environment" {
  description = "Environment identity written into tags, state key and resource names."
  type        = string
  default     = "staging"

  validation {
    condition     = var.environment == "staging"
    error_message = "This root is the practice environment; environment must be staging."
  }
}

variable "aws_region" {
  description = "Deployment region for this environment."
  type        = string
  default     = "us-east-1"
}

variable "expected_account_id" {
  description = "AWS account approved for the practice environment. Any other account fails the plan."
  type        = string
  validation {
    condition     = can(regex("^[0-9]{12}$", var.expected_account_id))
    error_message = "expected_account_id must be a 12-digit AWS account id."
  }
}

variable "forbidden_production_account_id" {
  description = "Account holding customer media. A practice plan must never target it."
  type        = string
  default     = ""
}

variable "media_bucket_name" {
  description = "Practice media bucket. A dedicated bucket, not the customer bucket."
  type        = string
  validation {
    condition     = !can(regex("vivid-gen-assets$", var.media_bucket_name))
    error_message = "The practice environment must not use the customer media bucket."
  }
}

variable "cors_allowed_origins" {
  description = "Origins allowed to upload directly from the browser in this environment."
  type        = list(string)
  default     = ["https://staging.vividgen.invalid"]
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
