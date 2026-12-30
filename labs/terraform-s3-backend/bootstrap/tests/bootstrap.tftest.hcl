# AWS には接続しない
mock_provider "aws" {
  mock_data "aws_caller_identity" {
    defaults = { account_id = "111122223333" }
  }
  mock_data "aws_region" {
    defaults = { region = "ap-northeast-1" }
  }
  mock_resource "aws_kms_key" {
    defaults = {
      arn = "arn:aws:kms:ap-northeast-1:111122223333:key/00000000-0000-0000-0000-000000000000"
    }
  }
}

variables {
  account_id = "111122223333"
  expires_on = "2027-01-31"
}

run "bucket_is_in_account_regional_namespace" {
  assert {
    condition = output.bucket_names == {
      plain = "tfs3lab-plain-111122223333-ap-northeast-1-an"
      kms   = "tfs3lab-kms-111122223333-ap-northeast-1-an"
    }
    error_message = "バケット名が <名前>-<アカウント ID>-<リージョン>-an になっていない"
  }

  assert {
    condition     = alltrue([for b in aws_s3_bucket.state : b.bucket_namespace == "account-regional"])
    error_message = "アカウント専用の名前空間になっていない"
  }
}

run "bucket_is_protected_and_tagged" {
  assert {
    condition     = alltrue([for v in aws_s3_bucket_versioning.state : v.versioning_configuration[0].status == "Enabled"]) && length(aws_s3_bucket_versioning.state) == 2
    error_message = "バージョニングが有効でない"
  }

  assert {
    condition = length(aws_s3_bucket_public_access_block.state) == 2 && alltrue([
      for p in aws_s3_bucket_public_access_block.state :
      p.block_public_acls && p.block_public_policy && p.ignore_public_acls && p.restrict_public_buckets
    ])
    error_message = "公開の遮断が 4 つともそろっていない"
  }

  assert {
    condition = alltrue([
      for r in concat(values(aws_s3_bucket.state), [aws_kms_key.state]) :
      r.tags["Experiment"] == "terraform-s3-backend" && r.tags["ExpiresOn"] == "2027-01-31"
    ])
    error_message = "実験名と期限のタグがない"
  }
}

run "kms_bucket_defaults_to_lab_key" {
  assert {
    condition     = one(one(aws_s3_bucket_server_side_encryption_configuration.kms.rule).apply_server_side_encryption_by_default).kms_master_key_id == aws_kms_key.state.arn
    error_message = "kms バケットの既定が検証用の KMS キーでない"
  }
}

run "kms_bucket_settings_can_be_changed" {
  variables {
    kms_bucket_sse_algorithm = "AES256"
    kms_bucket_versioning    = "Suspended"
  }

  assert {
    condition = alltrue([
      for r in aws_s3_bucket_server_side_encryption_configuration.kms.rule :
      !r.bucket_key_enabled && alltrue([for d in r.apply_server_side_encryption_by_default : d.sse_algorithm == "AES256" && d.kms_master_key_id != aws_kms_key.state.arn])
    ])
    error_message = "SSE-S3 に変えたのに、KMS キーか Bucket Key の設定が残っている"
  }

  assert {
    condition     = { for kind, v in aws_s3_bucket_versioning.state : kind => v.versioning_configuration[0].status } == { plain = "Enabled", kms = "Suspended" }
    error_message = "バージョニングの変更が kms バケットだけに効いていない"
  }
}

run "bucket_key_can_be_disabled_alone" {
  variables {
    kms_bucket_key_enabled = false
  }

  assert {
    condition = alltrue([
      for r in aws_s3_bucket_server_side_encryption_configuration.kms.rule :
      !r.bucket_key_enabled && alltrue([for d in r.apply_server_side_encryption_by_default : d.sse_algorithm == "aws:kms" && d.kms_master_key_id == aws_kms_key.state.arn])
    ])
    error_message = "Bucket Key だけが無効になっていない"
  }
}

run "rejects_bad_account_id" {
  command = plan
  variables {
    account_id = "1234"
  }
  expect_failures = [var.account_id]
}

run "rejects_impossible_date" {
  command = plan
  variables {
    expires_on = "2027-02-31"
  }
  expect_failures = [var.expires_on]
}

run "rejects_too_long_prefix" {
  command = plan
  variables {
    name_prefix = "abcdefghijklmnopqrstuvwxyz0"
  }
  expect_failures = [var.name_prefix]
}
