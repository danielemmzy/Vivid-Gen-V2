# Private media storage: bucket configuration only.
#
# The bucket itself is NOT declared as a new resource. An existing
# `vivid-gen-assets` bucket already holds customer media in account
# 039077527990; declaring `resource "aws_s3_bucket"` would plan a second bucket
# and a subsequent apply would either fail or invite a replacement. Adoption is
# an import operation (see ../ADOPTION.md), not a create.

data "aws_s3_bucket" "media" {
  bucket = var.bucket_name
}

resource "aws_s3_bucket_public_access_block" "media" {
  bucket                  = var.bucket_name
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_ownership_controls" "media" {
  bucket = var.bucket_name
  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "media" {
  bucket = var.bucket_name
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
    bucket_key_enabled = true
  }
}

resource "aws_s3_bucket_versioning" "media" {
  bucket = var.bucket_name
  versioning_configuration {
    status = "Enabled"
  }
}

locals {
  # Keep objects at least as long as the application trash window (30 days) so
  # infrastructure lifecycle rules can never outlive application recovery.
  noncurrent_days = max(var.noncurrent_version_expiry_days, 30)
}

resource "aws_s3_bucket_lifecycle_configuration" "media" {
  bucket = var.bucket_name

  rule {
    id     = "abort-incomplete-multipart"
    status = "Enabled"
    filter {}
    abort_incomplete_multipart_upload {
      days_after_initiation = 7
    }
  }

  rule {
    id     = "expire-superseded-versions"
    status = "Enabled"
    filter {}
    noncurrent_version_expiration {
      noncurrent_days = local.noncurrent_days
    }
  }

  # Application-level deletion (trash, retention) remains authoritative; this
  # module never expires current objects.
  depends_on = [aws_s3_bucket_versioning.media]
}

resource "aws_s3_bucket_cors_configuration" "media" {
  bucket = var.bucket_name

  cors_rule {
    id              = "browser-direct-upload"
    allowed_methods = ["PUT", "GET", "HEAD"]
    allowed_origins = var.cors_allowed_origins
    allowed_headers = ["content-type", "content-md5", "x-amz-*"]
    expose_headers  = ["ETag"]
    max_age_seconds = var.cors_max_age_seconds
  }
}

# NOTE: the bucket policy is intentionally NOT managed here. Two modules writing
# `aws_s3_bucket_policy` for the same bucket silently overwrite each other, so the
# environment root owns exactly one policy that composes the TLS-only deny with
# the CloudFront origin-access statement (see environments/*/main.tf).
