terraform {
  required_version = "~> 1.17.0"

  # bucket と allowed_account_ids は local/、key と暗号化の設定は cases/ のファイルで渡す
  backend "s3" {
    region       = "ap-northeast-1"
    use_lockfile = true
  }
}

variable "dummy_secret" {
  description = "state に入る、機密に見立てた値。本物の機密を入れない"
  type        = string
  default     = "dummy-not-a-real-secret"
  sensitive   = true
}

variable "hold_seconds" {
  description = "apply を引き延ばす秒数。ロックを観察するときに使う"
  type        = number
  default     = 0
}

# terraform_data は Terraform に組み込みで、AWS の資源を作らない
resource "terraform_data" "secret" {
  input = var.dummy_secret
}

resource "terraform_data" "hold" {
  provisioner "local-exec" {
    # exec で、Terraform の子プロセスを sleep だけにする（PID で止められるように）
    command = "exec sleep ${var.hold_seconds}"
  }
}

output "dummy_secret" {
  value     = terraform_data.secret.output
  sensitive = true
}
