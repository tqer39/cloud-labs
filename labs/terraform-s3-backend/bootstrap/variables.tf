variable "account_id" {
  description = "検証用アカウントの ID。違うアカウントの認証情報なら plan の時点で止まる"
  type        = string

  validation {
    condition     = can(regex("^[0-9]{12}$", var.account_id))
    error_message = "account_id は 12 桁の数字で指定してください。"
  }
}

variable "expires_on" {
  description = "この日までに消す、という期限（YYYY-MM-DD）。タグに付くだけで、自動では消えない"
  type        = string

  validation {
    condition     = can(regex("^[0-9]{4}-[0-9]{2}-[0-9]{2}$", var.expires_on)) && can(timeadd("${var.expires_on}T00:00:00Z", "0s"))
    error_message = "expires_on は YYYY-MM-DD の実在する日付で指定してください。"
  }
}

variable "name_prefix" {
  description = "バケット名の先頭。後ろに -plain / -kms と、アカウント専用の名前空間の接尾辞が付く"
  type        = string
  default     = "tfs3lab"

  validation {
    # 63 文字の上限 - 接尾辞 31 文字（-<12 桁>-ap-northeast-1-an）- "-plain" 6 文字
    condition     = can(regex("^[a-z0-9][a-z0-9-]*$", var.name_prefix)) && length(var.name_prefix) <= 26
    error_message = "name_prefix は小文字の英数字とハイフンで、26 文字以内にしてください。"
  }
}

# 以下は問い 7 で、kms バケットの設定を 1 つだけ変えるときに -var で渡す。渡さずに apply すると元に戻る

variable "kms_bucket_sse_algorithm" {
  description = "kms バケットの既定の暗号化"
  type        = string
  default     = "aws:kms"

  validation {
    condition     = contains(["aws:kms", "AES256"], var.kms_bucket_sse_algorithm)
    error_message = "kms_bucket_sse_algorithm は aws:kms か AES256 にしてください。"
  }
}

variable "kms_bucket_key_enabled" {
  description = "kms バケットの S3 Bucket Key を使うか"
  type        = bool
  default     = true
}

variable "kms_bucket_versioning" {
  description = "kms バケットのバージョニング。一度有効にしたバケットは、無効（Disabled）には戻せない"
  type        = string
  default     = "Enabled"

  validation {
    condition     = contains(["Enabled", "Suspended"], var.kms_bucket_versioning)
    error_message = "kms_bucket_versioning は Enabled か Suspended にしてください。"
  }
}
