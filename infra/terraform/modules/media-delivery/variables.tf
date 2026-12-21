variable "name_prefix" {
  description = "Prefix for the distribution and its policies, e.g. vividgen-media-staging."
  type        = string
}

variable "origin_bucket_regional_domain_name" {
  description = "Private S3 regional domain of the media bucket. The origin stays private; only this distribution may read it."
  type        = string
}


variable "aliases" {
  description = "Optional custom hostnames. Empty means the CloudFront domain is used."
  type        = list(string)
  default     = []
}

variable "price_class" {
  description = "CloudFront price class. PriceClass_100 keeps traffic in North America/Europe for the cheapest delivery at launch."
  type        = string
  default     = "PriceClass_100"

  validation {
    condition     = contains(["PriceClass_100", "PriceClass_200", "PriceClass_All"], var.price_class)
    error_message = "price_class must be one of PriceClass_100, PriceClass_200, PriceClass_All."
  }
}

variable "trusted_key_group_id" {
  description = "CloudFront key group whose public keys sign customer media URLs. Required: without it the distribution would serve private objects to any viewer that knows the path."
  type        = string

  validation {
    condition     = can(regex("^[a-f0-9-]{36}$", var.trusted_key_group_id))
    error_message = "trusted_key_group_id must be a CloudFront key group id (UUID)."
  }
}

variable "acm_certificate_arn" {
  description = "ACM certificate (us-east-1) for custom aliases; null keeps the CloudFront default certificate."
  type        = string
  default     = null
}

variable "logging_bucket_domain_name" {
  description = "Optional S3 logging bucket *domain name* (not ARN). Empty disables access logging, which is recorded as an accepted finding in the security notes."
  type        = string
  default     = ""
}

variable "tags" {
  description = "Tags applied to module resources."
  type        = map(string)
  default     = {}
}
