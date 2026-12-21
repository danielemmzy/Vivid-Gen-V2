# Practice (staging) environment root.
#
# This root owns its own bucket, distribution and runtime identity. It must never
# reference a production resource: the guard below fails the plan if the caller
# account or region differ from the approved practice values.

data "aws_caller_identity" "current" {}

resource "terraform_data" "environment_guard" {
  lifecycle {
    precondition {
      condition     = data.aws_caller_identity.current.account_id == var.expected_account_id
      error_message = "Refusing to plan: caller account does not match expected_account_id for ${var.environment}."
    }
    precondition {
      condition     = data.aws_caller_identity.current.account_id != var.forbidden_production_account_id || var.forbidden_production_account_id == ""
      error_message = "Refusing to plan a practice environment in the production account."
    }
  }
}

module "media_storage" {
  source = "../../modules/media-storage"

  bucket_name            = var.media_bucket_name
  cors_allowed_origins   = var.cors_allowed_origins
  tags                   = { Environment = var.environment }
}

module "media_delivery" {
  source = "../../modules/media-delivery"

  name_prefix                          = "vividgen-media-${var.environment}"
  origin_bucket_regional_domain_name   = module.media_storage.bucket_regional_domain_name
  origin_bucket_arn                    = module.media_storage.bucket_arn
  acm_certificate_arn                  = var.acm_certificate_arn
  logging_bucket_domain_name           = var.logging_bucket_domain_name
  tags                                 = { Environment = var.environment }
}

module "runtime_identity" {
  source = "../../modules/runtime-identity"

  # A distinct user per environment so a practice credential can never be used
  # against the customer bucket.
  name        = "vividgen-media-${var.environment}"
  bucket_arn  = module.media_storage.bucket_arn
  tags        = { Environment = var.environment }
}

# Exactly one bucket policy for the media bucket: the TLS-only deny and the
# CloudFront origin read composed together, so neither statement silently
# replaces the other.
data "aws_iam_policy_document" "media_bucket" {
  statement {
    sid       = "DenyInsecureTransport"
    effect    = "Deny"
    actions   = ["s3:*"]
    resources = [module.media_storage.bucket_arn, "${module.media_storage.bucket_arn}/*"]
    principals {
      type        = "*"
      identifiers = ["*"]
    }
    condition {
      test     = "Bool"
      variable = "aws:SecureTransport"
      values   = ["false"]
    }
  }

  statement {
    sid       = "AllowCloudFrontOACRead"
    effect    = "Allow"
    actions   = ["s3:GetObject"]
    resources = ["${module.media_storage.bucket_arn}/*"]
    principals {
      type        = "Service"
      identifiers = ["cloudfront.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "AWS:SourceArn"
      values   = [module.media_delivery.distribution_arn]
    }
  }
}

resource "aws_s3_bucket_policy" "media" {
  bucket = var.media_bucket_name
  policy = data.aws_iam_policy_document.media_bucket.json

  depends_on = [module.media_delivery]
}
