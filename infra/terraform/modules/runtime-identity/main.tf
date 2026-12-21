# Runtime identity for the application.
#
# Least privilege rules applied here:
#   * actions are enumerated (no `s3:*`); the bucket is scoped by ARN and prefix;
#   * no iam:* action is granted — the runtime cannot create or modify policies,
#     attach roles or pass roles, which removes the privilege-escalation path
#     that a broad provisioner policy would otherwise create;
#   * the policy is attached to exactly one principal.

data "aws_iam_policy_document" "runtime" {
  statement {
    sid       = "ListBucketScopedPrefixes"
    effect    = "Allow"
    actions   = ["s3:ListBucket", "s3:GetBucketLocation"]
    resources = [var.bucket_arn]
    condition {
      test     = "StringLike"
      variable = "s3:prefix"
      values   = [for prefix in var.read_prefixes : trimsuffix(prefix, "*")]
    }
  }

  statement {
    sid       = "ReadScopedObjects"
    effect    = "Allow"
    actions   = ["s3:GetObject", "s3:GetObjectVersion"]
    resources = [for prefix in var.read_prefixes : "${var.bucket_arn}/${prefix}"]
  }

  statement {
    sid    = "WriteScopedObjects"
    effect = "Allow"
    actions = [
      "s3:PutObject",
      "s3:AbortMultipartUpload",
      "s3:ListMultipartUploadParts",
    ]
    resources = [for prefix in var.write_prefixes : "${var.bucket_arn}/${prefix}"]
  }

  statement {
    sid       = "DeleteRegenerableObjectsOnly"
    effect    = "Allow"
    actions   = ["s3:DeleteObject"]
    resources = [for prefix in var.delete_prefixes : "${var.bucket_arn}/${prefix}"]
  }
}

resource "aws_iam_policy" "runtime" {
  name        = "${var.name}-policy"
  description = "Private media access for the Vivid-Gen runtime (prefix-scoped, no IAM rights)"
  policy      = data.aws_iam_policy_document.runtime.json
  tags        = var.tags
}

resource "aws_iam_user" "runtime" {
  name = var.name
  path = "/"
  tags = var.tags
}

resource "aws_iam_user_policy_attachment" "runtime" {
  user       = aws_iam_user.runtime.name
  policy_arn = aws_iam_policy.runtime.arn
}

resource "aws_iam_access_key" "runtime" {
  count  = var.create_access_key ? 1 : 0
  user   = aws_iam_user.runtime.name
  status = "Active"
}
