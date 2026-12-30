variable "account_id" {
  description = "検証用アカウントの ID。違うアカウントの認証情報なら plan の時点で止まる"
  type        = string

  validation {
    condition     = can(regex("^[0-9]{12}$", var.account_id))
    error_message = "account_id は 12 桁の数字で指定してください。"
  }
}

variable "expires_on" {
  description = "この日までに消す、という期限（YYYY-MM-DD）"
  type        = string
}

variable "naming_case" {
  description = "試す書き方。main.tf の cases から選ぶ"
  type        = string

  validation {
    condition     = contains(["short-name", "no-namespace", "prefix-15", "prefix-6", "full-name"], var.naming_case)
    error_message = "naming_case は short-name、no-namespace、prefix-15、prefix-6、full-name のどれかです。"
  }
}
