data "aws_caller_identity" "current" {}
data "aws_region" "current" {}

locals {
  # plain: 暗号化の設定を書かない。kms: 既定の暗号化を SSE-KMS にする
  buckets = {
    for kind in ["plain", "kms"] :
    kind => "${var.name_prefix}-${kind}-${data.aws_caller_identity.current.account_id}-${data.aws_region.current.region}-an"
  }

  tags = {
    Experiment = "terraform-s3-backend"
    ExpiresOn  = var.expires_on
    ManagedBy  = "terraform"
  }
}

resource "aws_s3_bucket" "state" {
  for_each = local.buckets

  bucket           = each.value
  bucket_namespace = "account-regional"
  tags             = local.tags

  # 実験用なので、版が残っていても destroy で消せるようにする。本番の state 用バケットでは使わない
  force_destroy = true
}

resource "aws_s3_bucket_versioning" "state" {
  for_each = aws_s3_bucket.state

  bucket = each.value.id

  versioning_configuration {
    status = each.key == "kms" ? var.kms_bucket_versioning : "Enabled"
  }
}

resource "aws_s3_bucket_public_access_block" "state" {
  for_each = aws_s3_bucket.state

  bucket                  = each.value.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_kms_key" "state" {
  description             = "terraform-s3-backend lab"
  deletion_window_in_days = 7
  tags                    = local.tags
}

resource "aws_s3_bucket_server_side_encryption_configuration" "kms" {
  bucket = aws_s3_bucket.state["kms"].id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm     = var.kms_bucket_sse_algorithm
      kms_master_key_id = var.kms_bucket_sse_algorithm == "aws:kms" ? aws_kms_key.state.arn : null
    }

    # Bucket Key は SSE-KMS だけの設定
    bucket_key_enabled = var.kms_bucket_sse_algorithm == "aws:kms" && var.kms_bucket_key_enabled
    # 新しいバケットの既定と同じ値。書かないと、この設定で SSE-C の遮断が外れるおそれがある
    blocked_encryption_types = ["SSE-C"]
  }
}
