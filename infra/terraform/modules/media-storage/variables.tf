variable "bucket_name" {
  description = "Existing private media bucket name. This module never creates a replacement bucket; see ../ADOPTION.md."
  type        = string
}

variable "noncurrent_version_expiry_days" {
  description = "Days a superseded object version stays recoverable. Application-level trash (30 days) is separate and must not be undercut here."
  type        = number
  default     = 30
}

variable "cors_allowed_origins" {
  description = "Exact browser origins allowed to perform direct uploads. Never a wildcard: customer media uploads are authorised per account."
  type        = list(string)

  validation {
    condition     = alltrue([for origin in var.cors_allowed_origins : can(regex("^https://", origin))])
    error_message = "CORS origins must be explicit https origins."
  }
}

variable "cors_max_age_seconds" {
  description = "Preflight cache lifetime for browser uploads."
  type        = number
  default     = 3000
}

variable "tags" {
  description = "Tags applied to module resources."
  type        = map(string)
  default     = {}
}
