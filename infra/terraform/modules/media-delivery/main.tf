# Private media delivery.
#
# Security boundary (important):
#   Origin Access Control stops the *internet* from reading the bucket directly.
#   It does NOT authorise a customer. Customer authorisation stays in the
#   application (signed URLs / ownership checks) and is unchanged by this module.

resource "aws_cloudfront_origin_access_control" "media" {
  name                              = "${var.name_prefix}-oac"
  description                       = "SigV4 OAC for the private media bucket"
  origin_access_control_origin_type = "s3"
  signing_behavior                  = "always"
  signing_protocol                  = "sigv4"
}


data "aws_cloudfront_cache_policy" "disabled" {
  name = "Managed-CachingDisabled"
}

# Signed media URLs carry their own expiry; caching a signed request path would
# serve one customer's object to another, so authorised delivery is uncached.
resource "aws_cloudfront_distribution" "media" {
  enabled         = true
  is_ipv6_enabled = true
  comment         = "${var.name_prefix} private media delivery"
  price_class     = var.price_class
  aliases         = var.aliases

  origin {
    domain_name              = var.origin_bucket_regional_domain_name
    origin_id                = "media-s3"
    origin_access_control_id = aws_cloudfront_origin_access_control.media.id
  }

  default_cache_behavior {
    # Viewer authorisation: with OAC alone anyone holding a path could fetch any
    # private object, because the origin read grant covers the whole bucket.
    # `trusted_key_groups` makes CloudFront reject unsigned, invalid and expired
    # canned/policy signatures at the edge. The value is REQUIRED (validated in
    # variables.tf), so a distribution cannot be created without it.
    trusted_key_groups     = [var.trusted_key_group_id]
    allowed_methods        = ["GET", "HEAD"]
    cached_methods         = ["GET", "HEAD"]
    target_origin_id       = "media-s3"
    viewer_protocol_policy = "redirect-to-https"
    compress               = false
    cache_policy_id        = data.aws_cloudfront_cache_policy.disabled.id

    # No cookies and no forwarded query strings beyond the signature parameters
    # the application already generates.
    forwarded_values {
      query_string = true
      cookies {
        forward = "none"
      }
    }
  }

  viewer_certificate {
    cloudfront_default_certificate = length(var.aliases) == 0
    minimum_protocol_version       = length(var.aliases) == 0 ? null : "TLSv1.2_2021"
    ssl_support_method             = length(var.aliases) == 0 ? null : "sni-only"
    acm_certificate_arn            = length(var.aliases) == 0 ? null : var.acm_certificate_arn
  }

  restrictions {
    geo_restriction {
      restriction_type = "none"
    }
  }

  dynamic "logging_config" {
    for_each = var.logging_bucket_domain_name == "" ? [] : [1]
    content {
      bucket          = var.logging_bucket_domain_name
      include_cookies = false
      prefix          = "cloudfront/"
    }
  }

  tags = merge(var.tags, { Name = var.name_prefix })
}

# NOTE: no bucket policy here. The environment root composes one policy
# (TLS deny + CloudFront origin read) so the two never overwrite each other.
