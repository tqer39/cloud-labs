# cloud-labs

Hands-on cloud experiments with Terraform (AWS, Google Cloud).

クラウドの設定を、先に予想し、実際に動かして確かめる実験の置き場です。

| 実験 | 内容 |
| --- | --- |
| [terraform-s3-backend](labs/terraform-s3-backend/) | Terraform の S3 backend の暗号化、ロック、state の置き場所 |

## 検査

AWS の認証なしで動きます。CI でも同じものを実行します。

```sh
mise trust && mise install
mise run check
```

## 約束

- このリポジトリは公開です。アカウント ID、実際のバケット名、state、plan、認証情報を入れません。例には `111122223333` を使います。
- 検証用のアカウントだけを使います。実験ごとに、費用と消し方を README に書きます。
