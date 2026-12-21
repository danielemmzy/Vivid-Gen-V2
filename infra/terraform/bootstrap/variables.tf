variable "aws_region" {
  description = "Region that holds the Terraform state bucket. Must match the environment region for latency and cost reasons."
  type        = string
  default     = "us-east-1"

  validation {
    condition     = can(regex("^[a-z]{2}-[a-z]+-[0-9]$", var.aws_region))
    error_message = "aws_region must look like us-east-1."
  }
}

variable "expected_account_id" {
  description = "AWS account that owns the state bucket. A guard fails the plan when the caller does not match, so state cannot be created in the wrong account."
  type        = string

  validation {
    condition     = can(regex("^[0-9]{12}$", var.expected_account_id))
    error_message = "expected_account_id must be a 12-digit AWS account id."
  }
}

variable "state_bucket_name" {
  description = "Globally unique bucket name for Terraform state, e.g. vividgen-tfstate-<account-id>."
  type        = string

  validation {
    condition     = can(regex("^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$", var.state_bucket_name))
    error_message = "state_bucket_name must be a valid S3 bucket name."
  }
}

variable "noncurrent_state_expiry_days" {
  description = "How long superseded state versions stay recoverable. State is the recovery record for the infrastructure, so this is deliberately longer than ordinary data retention."
  type        = number
  default     = 90

  validation {
    condition     = var.noncurrent_state_expiry_days >= 30
    error_message = "Keep at least 30 days of state history; a shorter window makes recovery after a bad apply unrecoverable."
  }
}

variable "tags" {
  description = "Common tags applied to every bootstrap resource."
  type        = map(string)
  default = {
    Project   = "vivid-gen"
    ManagedBy = "terraform"
  }
}
