# Production environment root.
#
# This root owns the customer media bucket, its distribution and the runtime
# identity. It refuses to plan in any account other than the approved production
# account, and it refuses to plan while the required approvals flag is unset, so a
# practice session cannot accidentally reach customer data.

data "aws_caller_identity" "current" {}

resource "terraform_data" "environment_guard" {
  lifecycle {
    precondition {
      condition     = data.aws_caller_identity.current.account_id == var.expected_account_id
      error_message = "Refusing to plan: caller account does not match expected_account_id for ${var.environment}."
    }
    precondition {
      condition     = var.production_change_approved
      error_message = "Refusing to plan production changes until production_change_approved = true is set from an approved change record."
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
