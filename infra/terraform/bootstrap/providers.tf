provider "aws" {
  region = var.aws_region

  default_tags {
    tags = merge(var.tags, { Component = "state-bootstrap" })
  }
}
