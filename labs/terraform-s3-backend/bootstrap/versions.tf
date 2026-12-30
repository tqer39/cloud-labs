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
