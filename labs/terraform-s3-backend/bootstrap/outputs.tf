output "bucket_names" {
  description = "検証用バケットの名前"
  value       = { for kind, bucket in aws_s3_bucket.state : kind => bucket.bucket }
}

output "kms_key_arn" {
  description = "検証用の KMS キー"
  value       = aws_kms_key.state.arn
}

# workload/local/ に書き出して、terraform init の -backend-config に渡す
output "backend_config" {
  description = "backend に渡す実値（git に入れない）"
  value = {
    for kind, bucket in aws_s3_bucket.state : kind => <<-EOT
      bucket              = "${bucket.bucket}"
      allowed_account_ids = ["${var.account_id}"]
    EOT
  }
}
