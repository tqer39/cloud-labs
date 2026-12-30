terraform {
  required_version = "~> 1.17.0"

  required_providers {
    aws = {
      source = "hashicorp/aws"
      # bucket_namespace は 6.37.0 以降で使える
      version = ">= 6.37.0, < 7.0.0"
    }
  }
}

provider "aws" {
  region              = "ap-northeast-1"
  allowed_account_ids = [var.account_id]
}

data "aws_caller_identity" "current" {}
data "aws_region" "current" {}

locals {
  full_name = "tfs3lab-naming-${data.aws_caller_identity.current.account_id}-${data.aws_region.current.region}-an"

  # README の問い 6 で比べる書き方。null は「書かない」と同じ
  cases = {
    short-name   = { bucket = "tfs3lab-naming", bucket_prefix = null, bucket_namespace = "account-regional" }
    no-namespace = { bucket = local.full_name, bucket_prefix = null, bucket_namespace = null }
    prefix-15    = { bucket = null, bucket_prefix = "tfs3lab-naming-", bucket_namespace = "account-regional" }
    # 6 文字を試す条件なので、tfs3lab- を付けられない
    prefix-6  = { bucket = null, bucket_prefix = "tfs3l-", bucket_namespace = "account-regional" }
    full-name = { bucket = local.full_name, bucket_prefix = null, bucket_namespace = "account-regional" }
  }

  case = local.cases[var.naming_case]
}

resource "aws_s3_bucket" "this" {
  bucket           = local.case.bucket
  bucket_prefix    = local.case.bucket_prefix
  bucket_namespace = local.case.bucket_namespace

  tags = {
    Experiment = "terraform-s3-backend"
    ExpiresOn  = var.expires_on
    ManagedBy  = "terraform"
  }
}

resource "aws_s3_bucket_versioning" "this" {
  bucket = aws_s3_bucket.this.id

  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_public_access_block" "this" {
  bucket                  = aws_s3_bucket.this.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

output "bucket" {
  description = "できあがった名前と長さ"
  value = {
    name   = aws_s3_bucket.this.bucket
    length = length(aws_s3_bucket.this.bucket)
  }
}
