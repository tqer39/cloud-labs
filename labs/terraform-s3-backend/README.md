# 実験 1: Terraform の S3 backend

S3 backend の暗号化、ロック、state の置き場所を、**予想してから**動かして確かめます。
この README に答えは書いていません。予想の欄を埋めてから、コマンドを実行してください。

| 問い | 内容 |
| --- | --- |
| [1](#問い-1-encrypt-を書かない-state) | `encrypt` を書かなくても、state は暗号化されるか |
| [2](#問い-2-バケットの既定が-sse-kms-のときの鍵) | バケットの既定が SSE-KMS のとき、`encrypt` と `kms_key_id` で鍵はどう変わるか |
| [3](#問い-3-暗号化した-state-の機密の値) | 暗号化した state を `terraform state pull` すると、機密の値は読めるか |
| [4](#問い-4-ロック) | 強制終了と同時実行で、ロックはどうなるか。安全な外し方は何か |
| [5](#問い-5-state-用バケット自体の-state) | state 用バケット自体の state を、どこに置くか |
| [6](#問い-6-バケット名の組み立て方) | アカウント専用の名前空間の名前は、どの書き方なら作れるか |

## 構成

| 場所 | 役割 | AWS に作るもの |
| --- | --- | --- |
| `bootstrap/` | state 用のバケットと鍵を作る | S3 バケット 2 個、KMS キー 1 個 |
| `workload/` | S3 backend を使う側 | state とロックのオブジェクトだけ |
| `naming/` | バケット名の書き方を比べる（問い 6 だけで使う） | 空の S3 バケットを 1 個ずつ。すぐ消す |

- `plain` バケットには、暗号化の設定を書いていません。`kms` バケットは、既定の暗号化を、作った KMS キーの SSE-KMS にしています。
- バケット名は[アカウント専用の名前空間](https://docs.aws.amazon.com/AmazonS3/latest/userguide/gpbucketnamespaces.html)の形です。
  例: `tfstate-lab-plain-111122223333-ap-northeast-1-an`。
- 名前は、`aws_caller_identity` と `aws_region` の data から `bucket` に組み立て、`bucket_namespace = "account-regional"` を付けています。
- backend の `bucket` には、できあがった完全な名前が要ります。`backend` ブロックには変数、local、data を書けないので、`bootstrap/` の output を `-backend-config` で渡します。
- `workload/cases/` に、比べる条件を 1 つずつファイルにしてあります。実際のバケット名と鍵は `workload/local/`（git の対象外）に書き出します。

### SSE-C を外した理由

自分で鍵を渡す SSE-C（`sse_customer_key`）は、この実験で扱いません。
2026 年 4 月から、新しいバケットは [SSE-C の書き込みを既定で拒否します](https://docs.aws.amazon.com/AmazonS3/latest/userguide/default-s3-c-encryption-setting-faq.html)。
`PutBucketEncryption` で遮断を外せば使えますが、既定の安全策をわざわざ外すことになり、この実験の問いにも要らないためです。

## 費用

2026-12-30 に、公式の料金（[S3](https://aws.amazon.com/s3/pricing/)、[KMS](https://aws.amazon.com/kms/pricing/)、東京リージョン、税別）で計算しました。S3 と KMS の無料枠は引いていません。

| 項目 | 単価 | 1 回通す（鍵は 3 時間） | 消し忘れた 1 か月 |
| --- | --- | --- | --- |
| KMS キー 1 個 | 1 USD / 月（時間割り） | 0.0041 USD | 1.00 USD |
| KMS の要求 | 0.03 USD / 1 万回 | 200 回で 0.0006 USD | 0 USD |
| S3 の PUT・LIST など | 0.0047 USD / 1,000 回 | 500 回で 0.0024 USD | 0 USD |
| S3 の GET・HEAD など | 0.0037 USD / 1 万回 | 1,000 回で 0.0004 USD | 0 USD |
| S3 の保存 | 0.025 USD / GB・月 | 1 MB 未満で、ほぼ 0 USD | 1 MB 未満で、ほぼ 0 USD |
| **合計** | | **約 0.01 USD** | **約 1 USD** |

- 要求の回数は、多めに置いた見積もりです。
- 削除待ちの KMS キーに、月額はかかりません。削除を取り消すと、待っていた間の分もかかります。
- `ExpiresOn` タグは目印です。期限が来ても自動では消えません。

## 準備

### 必要なもの

- `mise`、AWS CLI v2、`jq`
- **検証用アカウント**へのログイン。本番や管理用のアカウントは使いません。
- 権限: 検証用アカウントの管理者相当が簡単です。絞るなら次のとおりです。

| 対象 | 操作 |
| --- | --- |
| 本体のバケット: `arn:aws:s3:::tfstate-lab-*` と `arn:aws:s3:::tfstate-lab-*/*` | `s3:*` |
| 問い 6 のバケット: `arn:aws:s3:::tfstate-naming*` と `arn:aws:s3:::tflab-*`、それぞれに `/*` を付けたもの | `s3:*` |
| 残ったバケットの確認（`Resource: "*"`） | `s3:ListAllMyBuckets` |
| KMS（キーの作成は `Resource: "*"`） | `CreateKey` `TagResource` `UntagResource` `DescribeKey` `GetKeyPolicy` `PutKeyPolicy` `GetKeyRotationStatus` `ListResourceTags` `ScheduleKeyDeletion` `Encrypt` `Decrypt` `GenerateDataKey` |
| 片付けの確認（`Resource: "*"`） | `tag:GetResources` |

`bootstrap/` の `name_prefix` を変えるときは、`tfstate-lab-*` も同じ名前に変えます。

**権限不足は、実験の結果として記録しません。** エラーに `AccessDenied`、`is not authorized to perform`、`StatusCode: 403` のどれかがあれば、まず権限を疑います。

1. エラーに出た操作名と ARN を、上の表と見比べる。組織の SCP などで拒否されていることもある。
2. 途中まで作られていることがあるので、`terraform state list` を見て destroy する。
3. 権限を直し、同じ条件を最初からやり直す。それでも同じエラーなら、エラーの全文を実際の欄に書く。

### ログインと取り違えの確認

macOS の zsh は、そのままだと行末の `#` をコメントとして扱いません。ターミナルごとに、先に `setopt interactive_comments` を実行します。

```sh
cd labs/terraform-s3-backend
mise trust && mise install

export AWS_PROFILE=<検証用アカウントのプロファイル>
export AWS_REGION=ap-northeast-1 AWS_PAGER=
aws sso login   # SSO を使う場合

cp bootstrap/terraform.tfvars.example bootstrap/terraform.tfvars
# terraform.tfvars の account_id と expires_on を、実際の値に書き換える
```

`account_id` は、ログイン中のアカウントから写さず、検証用アカウントの一覧など別の場所から写します。
そうしないと、取り違えに気づけません。書いたら、2 つが同じか確かめます。

```sh
aws sts get-caller-identity --query Account --output text
grep account_id bootstrap/terraform.tfvars
```

違うアカウントなら、provider と backend の `allowed_account_ids` でも止まります。

### バケットと鍵を作る

ここから費用がかかります。[片付け](#片付け)を先に読んでください。

```sh
terraform -chdir=bootstrap init
terraform -chdir=bootstrap plan -out=bootstrap.tfplan   # 作るものが 8 個か確かめる
terraform -chdir=bootstrap apply bootstrap.tfplan

mkdir -p workload/local
for kind in plain kms; do
  terraform -chdir=bootstrap output -json backend_config | jq -r ".${kind}" > "workload/local/${kind}.s3.tfbackend"
done
terraform -chdir=bootstrap output -raw kms_key_arn |
  sed 's/.*/kms_key_id = "&"/' > workload/local/key.s3.tfbackend
```

観察に使う変数を、**開いているターミナルごとに**設定します。

```sh
export PLAIN_BUCKET="$(terraform -chdir=bootstrap output -json bucket_names | jq -r .plain)"
export KMS_BUCKET="$(terraform -chdir=bootstrap output -json bucket_names | jq -r .kms)"
```

以降の `terraform` は、すべて `workload/` で実行します。

```sh
cd workload
```

> [!WARNING]
> 記録を公開する前に、アカウント ID、バケット名、鍵の ARN、ロック情報の `Who`（ユーザー名とホスト名）を消してください。
> 記録には「検証用の鍵」「AWS 管理の鍵」「なし」のように書けば足ります。

## 問い 1: `encrypt` を書かない state

条件は [`plain-none`](workload/cases/plain-none.s3.tfbackend) です。バケットにも backend にも、暗号化の設定を書いていません。

| | 記録 |
| --- | --- |
| 予想（暗号化されるか、方式は何か） | |
| そう考えた理由 | |

```sh
terraform init -reconfigure \
  -backend-config=cases/plain-none.s3.tfbackend \
  -backend-config=local/plain.s3.tfbackend
terraform apply

aws s3api get-bucket-encryption --bucket "$PLAIN_BUCKET"
aws s3api head-object --bucket "$PLAIN_BUCKET" --key plain-none/terraform.tfstate \
  --query '{SSE: ServerSideEncryption, KmsKey: SSEKMSKeyId}'
```

| | 記録 |
| --- | --- |
| 実際（`get-bucket-encryption`） | |
| 実際（`head-object`） | |
| 予想との違いと、分かったこと | |

## 問い 2: バケットの既定が SSE-KMS のときの鍵

`kms` バケットの既定は SSE-KMS で、鍵は「検証用の鍵」です。先に、すべての行の予想を書きます。

| 条件 | バケットの既定 | `encrypt` | `kms_key_id` | 予想（SSE と鍵） | 実際（SSE と鍵） |
| --- | --- | --- | --- | --- | --- |
| `kms-none` | SSE-KMS | なし | なし | | |
| `kms-encrypt` | SSE-KMS | `true` | なし | | |
| `kms-encrypt-key` | SSE-KMS | `true` | 検証用の鍵 | | |
| `plain-key-only` | 設定なし | なし | 検証用の鍵 | | |

```sh
# 条件 1: kms-none
terraform init -reconfigure \
  -backend-config=cases/kms-none.s3.tfbackend \
  -backend-config=local/kms.s3.tfbackend
terraform apply

# 条件 2: kms-encrypt
terraform init -reconfigure \
  -backend-config=cases/kms-encrypt.s3.tfbackend \
  -backend-config=local/kms.s3.tfbackend
terraform apply

# 条件 3: kms-encrypt-key
terraform init -reconfigure \
  -backend-config=cases/kms-encrypt-key.s3.tfbackend \
  -backend-config=local/kms.s3.tfbackend \
  -backend-config=local/key.s3.tfbackend
terraform apply

# 条件 4: plain-key-only
terraform init -reconfigure \
  -backend-config=cases/plain-key-only.s3.tfbackend \
  -backend-config=local/plain.s3.tfbackend \
  -backend-config=local/key.s3.tfbackend
terraform apply
```

```sh
for c in kms-none kms-encrypt kms-encrypt-key; do
  echo "== $c"
  aws s3api head-object --bucket "$KMS_BUCKET" --key "$c/terraform.tfstate" \
    --query '{SSE: ServerSideEncryption, KmsKey: SSEKMSKeyId}'
done
echo "== plain-key-only"
aws s3api head-object --bucket "$PLAIN_BUCKET" --key plain-key-only/terraform.tfstate \
  --query '{SSE: ServerSideEncryption, KmsKey: SSEKMSKeyId}'

cat local/key.s3.tfbackend   # 検証用の鍵と見比べる
```

| | 記録 |
| --- | --- |
| 予想と違った条件 | |
| なぜそうなったか（確かめた文書や、PUT のヘッダー） | |
| 自分が本番で書くなら、どの設定にするか | |

PUT のヘッダーは、`TF_LOG=TRACE terraform apply -replace=terraform_data.hold 2> trace.log` の後に
`grep -i x-amz-server-side trace.log` で見られます。ログにはアカウントの情報が入るので、公開しません。

## 問い 3: 暗号化した state の機密の値

`dummy_secret` は `sensitive = true` の変数で、値は `dummy-not-a-real-secret` です。本物の機密は入れません。

| 見る場所 | 予想（値は読めるか） | 実際 |
| --- | --- | --- |
| `terraform output` | | |
| `terraform state show terraform_data.secret` | | |
| `terraform state pull` | | |
| `aws s3 cp` で直接取ったオブジェクト | | |

```sh
terraform init -reconfigure \
  -backend-config=cases/kms-encrypt-key.s3.tfbackend \
  -backend-config=local/kms.s3.tfbackend \
  -backend-config=local/key.s3.tfbackend

terraform output
terraform state show terraform_data.secret
terraform state pull | grep dummy
aws s3 cp "s3://$KMS_BUCKET/kms-encrypt-key/terraform.tfstate" - | grep dummy
```

| | 記録 |
| --- | --- |
| 暗号化は、誰から何を守っているか | |
| 読める人を減らすには、どこを絞るか | |

## 問い 4: ロック

ターミナルを 2 つ使います。どちらも `workload/` にいて、`AWS_PROFILE` などの変数を設定した状態にします。

```sh
# 両方のターミナルで
export LOCK=plain-none/terraform.tfstate.tflock

# A だけで
terraform init -reconfigure \
  -backend-config=cases/plain-none.s3.tfbackend \
  -backend-config=local/plain.s3.tfbackend
```

| 場面 | 予想 | 実際 |
| --- | --- | --- |
| 4-1. A の apply 中に、B で plan する | | |
| 4-2. A を Ctrl-C で 1 回だけ止めた後、ロックは残るか | | |
| 4-3. A を `kill -9` した後、ロックは残るか | | |
| 4-3. その後の plan はどうなるか | | |
| 4-4. 違う ID で `force-unlock` するとどうなるか | | |

### 4-1. 同時に動かす

```sh
# A: 5 分かかる apply
terraform apply -auto-approve -var hold_seconds=300 -replace=terraform_data.hold
```

```sh
# B: A が動いている間に
aws s3 cp "s3://$PLAIN_BUCKET/$LOCK" - | jq .
terraform plan
```

### 4-2. Ctrl-C で止める

A で Ctrl-C を **1 回だけ**押し、終わるまで待ちます。

```sh
# B
aws s3api head-object --bucket "$PLAIN_BUCKET" --key "$LOCK"
terraform state list
```

### 4-3. 強制終了する

同じ PC の別の Terraform を巻き込まないように、名前では探さず、**A が控えた PID だけ**を止めます。

```sh
# A: 自分の PID を控えてから、同じ PID のまま Terraform に置き換わる
sh -c 'echo $$ > local/apply.pid; exec terraform apply -auto-approve -var hold_seconds=300 -replace=terraform_data.hold'
```

A に `Provisioning with 'local-exec'...` が出たら、B で PID と親子関係を確かめます。

```sh
# B
TF_PID="$(cat local/apply.pid)"
CHILD_PID="$(pgrep -P "$TF_PID")"
ps -o pid,ppid,lstart,command -p "$TF_PID"
ps -o pid,ppid,lstart,command -p "$CHILD_PID"
lsof -a -p "$TF_PID" -d cwd
```

次の 4 つがそろったときだけ、先へ進みます。1 つでも違えば止めずに、A の Ctrl-C で終えてやり直します。

- `TF_PID` のコマンドが、`hold_seconds=300` の付いた `terraform apply` で、開始時刻が A で始めた時刻と合う。
- `TF_PID` の作業ディレクトリ（`lsof` の `NAME`）が、この実験の `workload/` である。
- `CHILD_PID` が 1 個だけで、コマンドが `sleep 300` である。
- `CHILD_PID` の `PPID` が、`TF_PID` と同じである。

```sh
# B
kill -KILL "$TF_PID"
ps -o pid,ppid,lstart,command -p "$CHILD_PID"   # 残っていれば、さっきと同じ開始時刻の sleep 300 か確かめる
kill "$CHILD_PID"                               # 上で確かめられたときだけ実行する
rm local/apply.pid

aws s3api head-object --bucket "$PLAIN_BUCKET" --key "$LOCK"
terraform state list
terraform plan
```

### 4-4. ロックを外す

先に、外してよいと判断する条件と、使う方法を自分で決めます。

| 決めること | 予想 | 実際に試した結果 |
| --- | --- | --- |
| 外す前に、何を確かめるか | | |
| `terraform force-unlock <ID>` | | |
| ロックのオブジェクトを S3 から直接消す | | |
| `-lock=false` で続ける | | |
| 選んだ方法と理由 | | |

```sh
aws s3 cp "s3://$PLAIN_BUCKET/$LOCK" - | jq '{ID, Operation, Who, Created}'
pgrep -fl terraform    # 別の作業の Terraform も出る。lsof -a -p <PID> -d cwd で、この実験のものか見分ける

terraform force-unlock 00000000-0000-0000-0000-000000000000   # 違う ID
terraform force-unlock <確かめた ID>
terraform plan
```

外した後に、版がどう残ったかも見ます。

```sh
aws s3api list-object-versions --bucket "$PLAIN_BUCKET" --prefix "$LOCK" \
  --query '{Versions: length(Versions || `[]`), DeleteMarkers: length(DeleteMarkers || `[]`)}'
```

| | 記録 |
| --- | --- |
| 途中で止めた apply の後、state と実物はずれたか | |
| 版の数を見て、分かったこと | |

## 問い 5: state 用バケット自体の state

バケットを作る前に、そのバケットを backend にはできません。次の 3 案を比べます。

- **案 A**: `bootstrap/` の state を手元に置いたままにする（ここまでの状態）。
- **案 B**: 手元の state で作り、後から同じバケットへ移す。
- **案 C**: バケットを Terraform の外（AWS CLI や CloudFormation）で作り、Terraform の state を持たない。

| 観点 | 案 A の予想 | 案 B の予想 | 案 C の予想 | 試して分かったこと |
| --- | --- | --- | --- | --- |
| state をなくしたら、どう直すか | | | | |
| 複数人で変更できるか | | | | |
| バケットを消すとき、何が困るか | | | | |
| 設定のずれに気づけるか | | | | |
| 選ぶ案と理由 | | | | |

### 案 A を試す: 手元の state をなくす

```sh
cd ../bootstrap
mv terraform.tfstate terraform.tfstate.lost
terraform plan    # 見るだけ。apply しない
mv terraform.tfstate.lost terraform.tfstate
terraform plan    # 差分がない状態に戻ったか確かめる
```

### 案 B を試す: 同じバケットへ移す

```sh
cp terraform.tfstate terraform.tfstate.before-migrate
cp backend_override.tf.example backend_override.tf
terraform init -migrate-state -backend-config=../workload/local/plain.s3.tfbackend
terraform state list
terraform plan
aws s3 ls "s3://$PLAIN_BUCKET/bootstrap/"
```

見終わったら、**必ず手元に戻します**。戻す前に destroy しないでください。

```sh
rm backend_override.tf
terraform init -migrate-state
terraform state list    # 10 行（資源 8 個と data 2 個）あるか確かめる
```

案 C は、この実験では作りません。`bootstrap/main.tf` と同じ設定を AWS CLI で作るなら、何回の操作になるかを数えて比べます。

## 問い 6: バケット名の組み立て方

`naming/` で、`aws_s3_bucket` の書き方だけを変えて比べます。本体のバケットには影響しません。
先に [`naming/main.tf`](naming/main.tf) の `cases` を読み、すべての行の予想を書きます。

| 条件 | `bucket` | `bucket_prefix` | `bucket_namespace` | 予想（作れるか。だめなら plan と apply のどちらで止まるか） | 実際（できた名前と長さ、またはエラー） |
| --- | --- | --- | --- | --- | --- |
| `short-name` | 短い名前だけ | なし | `account-regional` | | |
| `no-namespace` | 完全な名前（末尾 `-an`） | なし | なし | | |
| `prefix-15` | なし | 15 文字 | `account-regional` | | |
| `prefix-6` | なし | 6 文字 | `account-regional` | | |
| `full-name` | 完全な名前を data から組み立てる | なし | `account-regional` | | |

`bucket_prefix` の 2 行は、バケット名の上限 63 文字と、接尾辞 `-111122223333-ap-northeast-1-an` の長さから予想します。

**1 条件ずつ、apply の成否にかかわらず destroy してから次へ進みます。** 途中でやめるときも、destroy までは実行します。

```sh
cd ../naming
cp ../bootstrap/terraform.tfvars terraform.tfvars
mkdir -p local
terraform init
```

state をなくしてもバケットを探せるように、作る前と作った後に、名前を `local/buckets.jsonl`（git の対象外）に残します。

```sh
export TF_VAR_naming_case=short-name    # 上の表の順に変える

# 作る前: 条件と、plan の時点で決まっている名前を記録する。bucket が null なら、apply で決まる
terraform plan -out=naming.tfplan
terraform show -json naming.tfplan | jq -c '{when: "before", time: (now | todate), case: .variables.naming_case.value}
  + (.planned_values.root_module.resources[] | select(.address == "aws_s3_bucket.this") | .values | {bucket, bucket_prefix})' \
  >> local/buckets.jsonl
tail -n 1 local/buckets.jsonl           # 今の条件が書けたか確かめてから apply する

terraform apply naming.tfplan

# 作った後: apply が失敗しても必ず実行する。バケットがなければ、何も足されない
terraform show -json | jq -c '{when: "after", time: (now | todate)}
  + (.values.root_module.resources[]? | select(.address == "aws_s3_bucket.this") | .values | {bucket, bucket_prefix})' \
  >> local/buckets.jsonl
terraform state list
terraform output bucket

terraform destroy
terraform state list                    # 何も出ない
aws s3api list-buckets --query 'Buckets[?starts_with(Name, `tfstate-naming`) || starts_with(Name, `tflab-`)].Name'
```

`state list` に何も出ず、`list-buckets` も `[]` になってから、次の条件へ進みます。
バケットが残っているのに state にないときは、[片付けの最後の手順](#state-がないのに資源が残っているとき)で消します。

バケットができたかは、`terraform state list` に `aws_s3_bucket.this` があるかで判断します。output は、できなかったときにも名前を出すことがあります。

最後の `full-name` では、destroy の前に、できあがった名前を backend に書く形を確かめます。

```sh
terraform output -json bucket | jq -r '"bucket = \"\(.name)\""'
```

| | 記録 |
| --- | --- |
| 予想と違った条件 | |
| エラーを返したのは、Terraform の provider か、AWS か | |
| `bucket_prefix` に使える最大の文字数 | |
| 本体の書き方（data から組み立てて `bucket` に書く）を選ぶ理由 | |

全部終わったら、`unset TF_VAR_naming_case` と `cd ../bootstrap` を実行します。

## 片付け

実験を途中でやめたときも、ここを最後まで実行します。`labs/terraform-s3-backend/` から始めます。
新しいターミナルなら、`AWS_PROFILE`、`AWS_REGION`、`PLAIN_BUCKET`、`KMS_BUCKET` を設定し直します（[準備](#準備)と同じ）。

### 1. 消す前に確かめる

```sh
cd bootstrap
ls backend_override.tf          # 「ない」と出るのが正しい。あれば問い 5 の手順で手元に戻す
terraform state list            # 10 行（資源 8 個と data 2 個）
terraform -chdir=../naming state list   # 何も出ない。出たら naming/ で destroy する（state をなくした場合は、手順 3 で見つける）
pgrep -fl 'terraform apply'     # この実験の apply がない（別の作業のものは止めない）

terraform output -raw kms_key_arn > ../workload/local/key-arn.txt   # 7 日後の確認に使う

for b in "$PLAIN_BUCKET" "$KMS_BUCKET"; do
  echo "== $b"
  aws s3api list-object-versions --bucket "$b" \
    --query '{Versions: Versions[].Key, DeleteMarkers: DeleteMarkers[].Key}'
done
```

`*.tflock` は、`DeleteMarkers` にあって `Versions` に古い版だけがあるなら、外れたロックの跡です。
今もロックが残っているかは、`aws s3 ls --recursive "s3://$PLAIN_BUCKET/"` に `.tflock` が出るかで分かります。
出たら、動いている Terraform がないことを確かめてから進みます。

`workload/` は AWS の資源を作らないので、destroy は要りません。

### 2. 消す

```sh
terraform destroy
```

`force_destroy = true` なので、残っている版、削除マーカー、ロックファイルもバケットごと消えます。元に戻せません。
KMS キーはすぐには消えず、7 日間の削除待ちになります。

### 3. 消えたことを確かめる

state は、なくすと「何もない」ように見えます。state ではなく、AWS に残っているものを見ます。

```sh
# この実験の名前で始まるバケットを、ログイン中のアカウントから探す。
# name_prefix を変えたときは、その名前も条件に足す
left_buckets() {
  aws s3api list-buckets --output text --query \
    'Buckets[?starts_with(Name, `tfstate-lab-`) || starts_with(Name, `tfstate-naming`) || starts_with(Name, `tflab-`)].[Name]'
}

aws sts get-caller-identity --query Account --output text   # 検証用アカウントか確かめる
left_buckets                                                # 何も出ず、エラーもない

# 控えた名前でも確かめる。すべて 404 Not Found
{ printf '%s\n' "$PLAIN_BUCKET" "$KMS_BUCKET"
  cat ../naming/local/buckets.jsonl 2>/dev/null | jq -r '.bucket // empty'; } | sort -u |
  while read -r b; do echo "== $b"; aws s3api head-bucket --bucket "$b"; done

aws kms describe-key --key-id "$(cat ../workload/local/key-arn.txt)" \
  --query 'KeyMetadata.{State: KeyState, DeletionDate: DeletionDate}'   # PendingDeletion

# 名前が違っても見つかるように、タグでも探す。S3 が出ない
aws resourcegroupstaggingapi get-resources \
  --tag-filters Key=Experiment,Values=terraform-s3-backend \
  --query 'ResourceTagMappingList[].ResourceARN'
```

- タグの検索は反映が遅れることがあり、消したバケットや削除待ちの鍵が出ることもあります。出た名前は `head-bucket` で確かめます。
- `403` は「消えた」ではなく、権限かアカウントの違いです。
  ただし、アカウント ID が入っていない短い名前は、ほかの人が同じ名前のバケットを持っていても `403` になります。`left_buckets` に出なければ、自分のバケットではありません。
- バケットが残っていたら、[最後の手順](#state-がないのに資源が残っているとき)で消し、この手順をやり直します。

### 4. 削除待ちが終わってから確かめる

`DeletionDate` から、さらに 24 時間ほど遅れることがあります。8 日後を目安に実行します。

```sh
aws kms describe-key --key-id "$(cat ../workload/local/key-arn.txt)"   # NotFoundException
```

### 5. 手元のファイルを消す

**手順 3 がすべて済むまで、state も、退避した state（`*.lost`、`*.before-migrate`、`*.backup`）も、`naming/local/` の記録も消しません。**
次のコマンドは、バケットが残っているとき、確認に失敗したとき、鍵が削除待ちでないときには、何も消しません。
`key-arn.txt` は手順 4 まで残します。

```sh
if left="$(left_buckets)" && [ -z "$left" ] &&
  [ "$(aws kms describe-key --key-id "$(cat ../workload/local/key-arn.txt)" --query KeyMetadata.KeyState --output text)" = PendingDeletion ]; then
  rm -rf .terraform ../workload/.terraform ../naming/.terraform ../naming/local
  find . ../naming -maxdepth 1 -type f \( -name 'terraform.tfstate*' -o -name '*.tfplan' -o -name terraform.tfvars \) -delete
  find ../workload/local -type f -name '*.s3.tfbackend' -delete
  rm -f ../workload/trace.log
else
  echo "消していません。手順 3 に戻ってください: ${left}"
fi
git -C .. status --short --ignored .    # 残ったファイルを確かめる
```

| 確認 | 日時と結果 |
| --- | --- |
| 本体のバケット 2 個が 404 | |
| 問い 6 のバケットが残っていない（名前とタグの両方で確認） | |
| 鍵が `PendingDeletion`、削除予定日 | |
| 鍵が `NotFoundException` | |
| 実際の費用（Cost Explorer。反映に 1 日ほどかかる） | |

### state がないのに資源が残っているとき

state をなくしたときや、apply が途中で失敗して destroy できないときの手順です。`bootstrap/` で実行します。

**1. 残っているバケットを探す。** 記録があれば見比べます。記録がなくても、名前とタグから探せます。

```sh
cat ../naming/local/buckets.jsonl
left_buckets    # 手順 3 の関数
aws resourcegroupstaggingapi get-resources --resource-type-filters s3 \
  --tag-filters Key=Experiment,Values=terraform-s3-backend --query 'ResourceTagMappingList[].ResourceARN'
```

**2. 所有者とタグを確かめて、1 個ずつ消す。** 次の関数は、ログイン中のアカウントかバケットの所有者が `terraform.tfvars` の `account_id` と違うとき、または `Experiment` タグが違うときは、消さずに終わります。
版と削除マーカーもすべて消し、元に戻せません。

```sh
ACCOUNT_ID="$(sed -n 's/^account_id *= *"\([0-9]*\)".*/\1/p' terraform.tfvars)"

delete_lab_bucket() {
  [ "$(aws sts get-caller-identity --query Account --output text)" = "$ACCOUNT_ID" ] || { echo "消していません: 検証用アカウントではない"; return 1; }
  tag="$(aws s3api get-bucket-tagging --bucket "$1" --expected-bucket-owner "$ACCOUNT_ID" \
    --query 'TagSet[?Key==`Experiment`].Value' --output text)" || { echo "消していません: 所有者かタグを確かめられない"; return 1; }
  [ "$tag" = terraform-s3-backend ] || { echo "消していません: この実験のタグがない"; return 1; }

  aws s3api list-object-versions --bucket "$1" --expected-bucket-owner "$ACCOUNT_ID" --output json |
    jq -r '(.Versions // []) + (.DeleteMarkers // []) | .[] | [.Key, .VersionId] | @tsv' |
    while IFS="$(printf '\t')" read -r key version; do
      aws s3api delete-object --bucket "$1" --key "$key" --version-id "$version" --expected-bucket-owner "$ACCOUNT_ID"
    done
  aws s3api delete-bucket --bucket "$1" --expected-bucket-owner "$ACCOUNT_ID"
}

delete_lab_bucket <消すバケット名>
```

作成の途中で失敗すると、タグが付いていないことがあります（`NoSuchTagSet`）。
そのときは、名前が `buckets.jsonl` の記録と合うか、`aws s3api list-buckets` の `CreationDate` が実験の時刻と合い、中身が空かを確かめます。
自分が作ったと言い切れるときだけ、`aws s3api delete-bucket --bucket <名前> --expected-bucket-owner "$ACCOUNT_ID"` で消します。空でないバケットは、このコマンドでは消えません。

**3. 鍵を探して、削除待ちにする。**

```sh
aws resourcegroupstaggingapi get-resources --resource-type-filters kms:key \
  --tag-filters Key=Experiment,Values=terraform-s3-backend --query 'ResourceTagMappingList[].ResourceARN'
aws kms describe-key --key-id <鍵の ARN> --query 'KeyMetadata.[Description, KeyState, CreationDate]'
aws kms schedule-key-deletion --key-id <鍵の ARN> --pending-window-in-days 7
echo <鍵の ARN> > ../workload/local/key-arn.txt
```

終わったら、[手順 3](#3-消えたことを確かめる) に戻ります。

## 参考

- [Terraform: S3 backend](https://developer.hashicorp.com/terraform/language/backend/s3)
- [Terraform: force-unlock](https://developer.hashicorp.com/terraform/cli/commands/force-unlock)
- [Amazon S3: バケットの既定の暗号化](https://docs.aws.amazon.com/AmazonS3/latest/userguide/bucket-encryption.html)
- [AWS KMS: キーの削除](https://docs.aws.amazon.com/kms/latest/developerguide/deleting-keys.html)
- [Terraform AWS provider: aws_s3_bucket](https://registry.terraform.io/providers/hashicorp/aws/latest/docs/resources/s3_bucket)
