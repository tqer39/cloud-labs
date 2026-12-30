# AWS には接続しない。名前が受け付けられるかは mock では分からないので、ここでは調べない
mock_provider "aws" {
  mock_data "aws_caller_identity" {
    defaults = { account_id = "111122223333" }
  }
  mock_data "aws_region" {
    defaults = { region = "ap-northeast-1" }
  }
}

variables {
  account_id = "111122223333"
  expires_on = "2027-01-31"
}

run "full_name_is_built_from_data" {
  command = plan
  variables {
    naming_case = "full-name"
  }

  assert {
    condition     = aws_s3_bucket.this.bucket == "tfstate-naming-111122223333-ap-northeast-1-an"
    error_message = "data から完全な名前を組み立てられていない"
  }
}

run "rejects_unknown_case" {
  command = plan
  variables {
    naming_case = "typo"
  }
  expect_failures = [var.naming_case]
}
