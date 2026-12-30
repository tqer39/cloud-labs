# 実験 1 の結果とおすすめの設定

> [!WARNING]
> 問いの答えが書いてあります。先に [README](README.md) の予想を埋めてから読んでください。

2026-12-30 に、検証用のアカウント（東京）で 1 回通した結果です。Terraform 1.17.3、AWS provider 6.75.0。

## 結果

| 問い | 結果 |
| --- | --- |
| 1. `encrypt` を書かない state | SSE-S3 で暗号化された。S3 の既定が効く |
| 2. 既定が SSE-KMS のバケット | `encrypt` なしは、バケットの既定（SSE-KMS）になる。**`encrypt = true` だけだと SSE-S3 になる。** `kms_key_id` も書けば、その鍵の SSE-KMS になる |
| 2. `kms_key_id` だけを書く | 指定した鍵は使われず、エラーも出ない。既定が SSE-S3 のバケットで試し、SSE-S3 になった |
| 3. 機密の値 | `state pull`、`state show`、S3 から取ったファイルで読めた。隠れたのは `terraform output` だけ |
| 4. 同時に動かす | 後から来た側が `412 PreconditionFailed` で止まる |
| 4. 途中で止める | Ctrl-C ではロックが外れる。強制終了では残り、次の plan が止まる |
| 4. `force-unlock` | 違う ID では断られる。正しい ID で外れる |
| 5. state をなくす | 実物があっても、plan は全部を新しく作ろうとする |
| 5. 自分が作ったバケットへ state を移す | 移せる。消す前に、手元へ戻す |
| 6. アカウント専用の名前空間 | 完全な名前と `bucket_namespace = "account-regional"` の組が確実。`bucket_prefix` は、東京では 6 文字まで。作れない書き方は、plan を通って apply で止まる |
| 7-1〜7-3. 暗号化の設定を変える | **今の state は変わらない。** `init` し直しても、差分のない apply でも同じ。state が書き直されると、新しい版だけが変わる |
| 7-4. バージョニングを停止する | 前の版は残る。停止中に書いた版は ID が `null` になり、書くたびに上書きされる |
| 7-5. ロックなしで同時に apply する | 両方とも成功と表示され、先に終わった側の結果が state から消える |

確かめていないこと:

- 既定が SSE-KMS のバケットで `kms_key_id` だけを書いた場合。[実装][client]と[仕様][s3-default]からは、指定した鍵ではなく、バケットの既定の鍵になる見込み
- 前の版から state を復元すること（7-4 で見たのは、どの版が残るかまで）
- バージョニングを停止したままの `terraform destroy`（有効に戻してから消したため）
- ロックのファイルを S3 から直接消す方法と、`-lock=false` で続ける方法
- Bucket Key による費用の差（設定が変わることだけを確かめた）

## おすすめの設定

「根拠」が「実験」の行は、上の結果で確かめました。それ以外は文書や判断によるもので、動かして確かめていません。

### 1 人の小さな検証用

| 設定 | 値 | 理由 | 根拠 |
| --- | --- | --- | --- |
| `use_lockfile` | `true` | 1 人でも、端末 2 つや CI と重なる。ないと、片方の結果がエラーなしで消える | 実験（問い 4、7-5） |
| `encrypt` | `true` | 方式を SSE-S3 に固定できる。費用は増えない。既定が SSE-KMS のバケットでは、`kms_key_id` も要る | 方式は実験（問い 1、2）、費用は[文書][s3-default] |
| `kms_key_id` | 書かない | 鍵 1 個で月 1 USD。1 人なら、鍵で読む人を分ける効果が小さい | [料金][kms-price]、判断 |
| バケットの既定の暗号化 | SSE-S3（既定のまま） | 設定しなくても暗号化される | 実験（問い 1） |
| バージョニング | 有効 | 前の版が残り、そこから state を復元できる。停止すると、停止中の内容は 1 つしか残らない | 版の残り方は実験（7-4）、復元は[文書][versioning] |
| 公開の遮断 | 4 つとも有効 | state には機密の値が平文で入る | 実験（問い 3）、[文書][sensitive] |
| `allowed_account_ids` | 使うアカウント | 取り違えを止める | [文書][backend] |
| バケット名 | 完全な名前を組み立て、`account-regional` を付ける | 他人の名前と重ならず、長さも読める | 実験（問い 6）、[文書][namespace] |
| バケット自体の state | 使い捨てなら手元。残すなら同じバケットへ移す | 手元の state をなくすと、Terraform で管理できなくなる | 実験（問い 5）、判断 |
| `force_destroy` | 使い捨てのときだけ `true` | 残す state を誤って消さない | 判断 |

### 複数人・長期用

上の表との違いだけを書きます。

| 設定 | 値 | 理由 | 根拠 |
| --- | --- | --- | --- |
| `encrypt` と `kms_key_id` | **必ず組で書く**（`true` と、自分で管理する鍵） | backend から特定の鍵を使わせるには、両方が要る。`encrypt = true` だけだと、backend が SSE-S3 を指定する。`kms_key_id` だけだと、その鍵は使われず、バケットの既定に従う。どちらもエラーは出ない | 実験（問い 2）。`kms_key_id` だけで既定が SSE-KMS の場合は、[実装][client]と[仕様][s3-default]からの判断 |
| バケットの既定の暗号化 | SSE-KMS（同じ鍵） | backend に何も書かなかったときに、同じ鍵が使われる。`encrypt = true` だけの書き間違いは防げない | 実験（問い 2） |
| 後から暗号化を変えるとき | 変えた後に state を書き直し、`head-object` で確かめる。古い鍵はすぐに消さない | 今の state も前の版も、前の鍵のまま残る | 実験（7-1、7-2） |
| Bucket Key | 有効 | KMS の要求を減らせる。state だけのバケットでは要求が少なく、効果は小さい | [文書][bucket-key]、判断 |
| `-lock-timeout` | CI で `5m` など | 重なったときに、すぐ失敗せず待つ | [AWS の推奨][aws-guide] |
| `required_version` | `>= 1.11` で、上限も決める | S3 のロックが正式になった版 | 下限は [AWS の推奨][aws-guide]、上限は判断 |
| バケットの分け方 | 環境ごとにアカウントかバケットを分ける | 間違いの影響と、読める人を限る | [AWS の推奨][aws-guide] |
| 権限 | state を**読める人**も絞る。本番への書き込みは CI と緊急用だけ | 読む権限があれば、暗号化していても機密の値が見える | 実験（問い 3）、[AWS の推奨][aws-guide] |
| 機密の値 | `ephemeral` や write-only の引数で、state に入れない | `sensitive` は表示を隠すだけ | 実験（問い 3）、[文書][sensitive] |
| バケットポリシー | TLS でない通信を拒否する | 通信中も守る | [AWS の推奨][aws-guide] |
| 監査 | CloudTrail のデータイベント。有料 | 誰が state を読み、ロックを外したかを追える | [AWS の推奨][aws-guide] |
| 復元 | バージョニングに加えて AWS Backup。古い版の保存期間も決める | 版だけでは、バケットごとの削除に弱い。版はロックのたびにも増える | 版の増え方は実験（問い 4）、ほかは [AWS の推奨][aws-guide] |
| `force_destroy` | 書かない。`prevent_destroy = true` を付ける | 残す state を誤って消さない | 判断 |

[client]: https://github.com/hashicorp/terraform/blob/v1.17.3/internal/backend/remote-state/s3/client.go#L369-L380
[s3-default]: https://docs.aws.amazon.com/AmazonS3/latest/userguide/bucket-encryption.html
[versioning]: https://docs.aws.amazon.com/AmazonS3/latest/userguide/Versioning.html
[backend]: https://developer.hashicorp.com/terraform/language/backend/s3
[sensitive]: https://developer.hashicorp.com/terraform/language/state/sensitive-data
[namespace]: https://docs.aws.amazon.com/AmazonS3/latest/userguide/gpbucketnamespaces.html
[bucket-key]: https://docs.aws.amazon.com/AmazonS3/latest/userguide/bucket-key.html
[aws-guide]: https://docs.aws.amazon.com/prescriptive-guidance/latest/terraform-aws-provider-best-practices/backend.html
[kms-price]: https://aws.amazon.com/kms/pricing/
