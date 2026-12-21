provider "aws" {
  region = var.aws_region

  # Every resource in this root carries the environment and owner, so cost and
  # cleanup queries never have to guess.
  default_tags {
    tags = merge(var.tags, { Environment = var.environment })
  }
}
