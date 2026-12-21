variable "name" {
  description = "IAM user/role name for the application runtime, e.g. vividgen-media-app."
  type        = string
}

variable "bucket_arn" {
  description = "ARN of the media bucket this runtime may use."
  type        = string
}

variable "read_prefixes" {
  description = "Object prefixes the runtime may read. Scoped per prefix so a bug cannot enumerate the whole bucket."
  type        = list(string)
  default     = ["uploads/*", "generations/*", "previews/*", "library/*"]
}

variable "write_prefixes" {
  description = "Object prefixes the runtime may write (and complete multipart uploads for)."
  type        = list(string)
  default     = ["uploads/*", "generations/*", "previews/*"]
}

variable "delete_prefixes" {
  description = "Prefixes the runtime may delete. Deliberately narrower: only regenerable previews are deletable by the application."
  type        = list(string)
  default     = ["previews/*"]
}

variable "create_access_key" {
  description = "Create an access key (long-lived). Disabled by default: the VPS runtime should use a rotated key or an external credential store, and CI uses OIDC instead."
  type        = bool
  default     = false
}

variable "tags" {
  description = "Tags applied to module resources."
  type        = map(string)
  default     = {}
}
