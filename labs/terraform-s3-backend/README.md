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
| [7](#問い-7-設定を変えて-apply-し直す) | 設定を 1 つずつ変えて apply し直すと、今ある state はどうなるか |

## 構成

| 場所 | 役割 | AWS に作るもの |
| --- | --- | --- |
| `bootstrap/` | state 用のバケットと鍵を作る | S3 バケット 2 個、KMS キー 1 個 |
| `workload/` | S3 backend を使う側 | state とロックのオブジェクトだけ |
| `naming/` | バケット名の書き方を比べる（問い 6 だけで使う） | 空の S3 バケットを 1 個ずつ。すぐ消す |
| `scripts/` | 強制終了（問い 4）と、state をなくしたときのバケットの削除 | なし |

- `plain` バケットには、暗号化の設定を書いていません。`kms` バケットは、既定の暗号化を、作った KMS キーの SSE-KMS にしています。
- バケット名は[アカウント専用の名前空間](https://docs.aws.amazon.com/AmazonS3/latest/userguide/gpbucketnamespaces.html)の形です。
  例: `tfs3lab-plain-111122223333-ap-northeast-1-an`。
- 名前は、この実験だけの `tfs3lab-` で始めます。例外は問い 6 の `prefix-6` です。6 文字の長さを試す条件なので `tfs3lab-` を付けられず、`tfs3l-` にしています。
- 名前は、`aws_caller_identity` と `aws_region` の data から `bucket` に組み立て、`bucket_namespace = "account-regional"` を付けています。
- backend の `bucket` には、できあがった完全な名前が要ります。`backend` ブロックには変数、local、data を書けないので、`bootstrap/` の output を `-backend-config` で渡します。
- `workload/cases/` に、比べる条件を 1 つずつファイルにしてあります。実際のバケット名と鍵は `workload/local/`（git の対象外）に書き出します。

### SSE-C を外した理由

自分で鍵を渡す SSE-C（`sse_customer_key`）は、この実験で扱いません。
2026 年 4 月から、新しいバケットは [SSE-C の書き込みを既定で拒否します](https://docs.aws.amazon.com/AmazonS3/latest/userguide/default-s3-c-encryption-setting-faq.html)。
`PutBucketEncryption` で遮断を外せば使えますが、既定の安全策をわざわざ外すことになり、この実験の問いにも要らないためです。

## 費用

2026-12-30 に、公式の料金（[S3](https://aws.amazon.com/s3/pricing/)、[KMS](https://aws.amazon.com/kms/pricing/)、東京リージョン、税別）で計算しました。S3 と KMS の無料枠は引いていません。

| 項目 | 単価 | 1 回通す（鍵は 5 時間） | 消し忘れた 1 か月 |
| --- | --- | --- | --- |
| KMS キー 1 個 | 1 USD / 月（時間割り） | 0.0068 USD | 1.00 USD |
| KMS の要求 | 0.03 USD / 1 万回 | 300 回で 0.0009 USD | 0 USD |
| S3 の PUT・LIST など | 0.0047 USD / 1,000 回 | 800 回で 0.0038 USD | 0 USD |
| S3 の GET・HEAD など | 0.0037 USD / 1 万回 | 1,600 回で 0.0006 USD | 0 USD |
| S3 の保存 | 0.025 USD / GB・月 | 1 MB 未満で、ほぼ 0 USD | 1 MB 未満で、ほぼ 0 USD |
| **合計** | | **約 0.01 USD** | **約 1 USD** |

- 要求の回数は、多めに置いた見積もりです。問い 7 と、コンソールで画面を見る分も入れています。
- 問い 7 で増えるのは、鍵を置く時間と要求だけです。新しい資源は作りません。
- 削除待ちの KMS キーに、月額はかかりません。削除を取り消すと、待っていた間の分もかかります。
- `ExpiresOn` タグは目印です。期限が来ても自動では消えません。

## 準備

### 必要なもの

- `mise`、AWS CLI v2、`jq`、Python 3.9 以上
- **検証用アカウント**へのログイン。本番や管理用のアカウントは使いません。
- 権限: 検証用アカウントの管理者権限。

**権限不足は、実験の結果として記録しません。** 管理者でも、組織の SCP などで拒否されることがあります。
エラーに `AccessDenied`、`is not authorized to perform`、`StatusCode: 403` のどれかがあれば、まず権限を疑います。
途中まで作られていることがあるので、`terraform state list` を見て destroy し、権限を直してから、同じ条件を最初からやり直します。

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

A で、次のスクリプトを実行します。

```sh
# A
python3 ../scripts/kill_apply.py
```

[`kill_apply.py`](scripts/kill_apply.py) は、4-1 と同じ apply を自分の子として起動し、ロックができて `sleep` に進んだ後に、その子を `SIGKILL` で止めます。
止めるのは自分が起動した Terraform だけで、同じ PC のほかの Terraform には影響しません。
`失敗:` と出たときは強制終了できていないので、4-3 の結果として記録せず、ロックを確かめてからやり直します。

終わったら、30 秒ほど待ってから観察します。残った `sleep` は自然に終わります。

```sh
# B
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

1 条件ずつ、次を実行します。`tee` で、作る前に表示される plan の名前と、作った後の名前（`id=`）を `local/apply.log`（git の対象外）に残します。

```sh
export TF_VAR_naming_case=short-name    # 上の表の順に変える
terraform apply -no-color 2>&1 | tee -a local/apply.log
```

```sh
terraform state list
terraform output bucket
```

バケットができたかは、`terraform state list` に `aws_s3_bucket.this` があるかで判断します。output は、できなかったときにも名前を出すことがあります。

```sh
terraform destroy
```

```sh
terraform state list    # 何も出ない
aws s3api list-buckets --query 'Buckets[?starts_with(Name, `tfs3lab-naming`) || starts_with(Name, `tfs3l-`)].Name'    # []
```

`state list` に何も出ず、`list-buckets` も `[]` になってから、次の条件へ進みます。
バケットが残っているのに state にないときは、[片付けの最後の手順](#state-がないのに資源が残っているとき)で消します。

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

全部終わったら、`unset TF_VAR_naming_case` と `cd ../workload` を実行します。

## 問い 7: 設定を変えて apply し直す

問い 2 では、条件ごとに別の state を作って比べました。ここでは、**同じ state（`changes/terraform.tfstate`）を使い続け**、設定を 1 つだけ変えて前後を比べます。
使うのは `kms` バケットだけで、新しいバケットや鍵は作りません。

| 回 | 変えるもの | 変える場所 | 元の値 → 変えた値 |
| --- | --- | --- | --- |
| [7-1](#7-1-backend-の-encrypt) | `encrypt` | backend | なし → `true` |
| [7-2](#7-2-バケットの既定の暗号化) | 既定の暗号化 | バケット | SSE-KMS → SSE-S3 |
| [7-3](#7-3-bucket-key) | Bucket Key | バケット | 有効 → 無効 |
| [7-4](#7-4-バージョニング) | バージョニング | バケット | 有効 → 停止（Suspended） |
| [7-5](#7-5-ロックなしの同時実行) | `use_lockfile` | backend | `true` → `false` |

`kms_key_id` の有無は問い 2 で比べたので、省きます。組み合わせも試しません。

**1 回ごとに元へ戻し、戻ったことを確かめてから次へ進みます。** 途中で止まったら続きからは再開せず、[途中で止まったとき](#途中で止まったとき)に進みます。

### 先に予想する

| 問い | 選択肢 | 予想と理由 | 実際 |
| --- | --- | --- | --- |
| 7-A. backend に `encrypt = true` を足した。すでにある state の暗号化は、いつ変わるか | ア. `init` し直したとき / イ. 次の `apply`（差分がなくても） / ウ. 差分のある `apply` で state が書き直されたとき / エ. もう変わらない | | |
| 7-B. バージョニングを停止して、state を 2 回書き直した。版の一覧はどうなるか | ア. 前の版が消え、最新だけになる / イ. 前の版が残り、2 個増える / ウ. 前の版が残り、1 個だけ増える / エ. 書き込みがエラーになる | | |
| 7-C. ロックなしで、A の apply 中に B も apply した。B が先に終わる。最後の state はどうなるか | ア. A がエラーになり、B の結果が残る / イ. A も B も成功し、両方の結果が残る / ウ. A も B も成功し、A の結果だけが残る / エ. A も B も成功し、B の結果だけが残る | | |

### 基準の state を作る

問い 5 で `bootstrap/` の state をバケットへ移した場合は、手元に戻してから始めます。

問い 7 は、**新しく開いたターミナル 1 つだけ**で、最後まで進めます。書き込む state を取り違えないためです。
[準備](#準備)のとおりにログイン先と変数を設定し、`workload/` に移ってから、次を実行します。

```sh
unset TF_DATA_DIR TF_CLI_ARGS TF_CLI_ARGS_init TF_CLI_ARGS_plan TF_CLI_ARGS_apply
export TF_WORKSPACE=default
export ACCOUNT_ID="$(sed -n 's/^account_id *= *"\([0-9]*\)".*/\1/p' ../bootstrap/terraform.tfvars)"

# 問い 7 の backend に切り替える。変える設定だけを引数で足す
use_backend() {
  terraform init -reconfigure \
    -backend-config=cases/changes.s3.tfbackend \
    -backend-config=local/kms.s3.tfbackend "$@"
}

# 実際に使う宛先と設定を照合する。引数は、encrypt と use_lockfile の期待する値
check_backend() {
  [ -z "${TF_DATA_DIR:-}" ] && [ "$(terraform workspace show)" = default ] &&
    jq -e --arg bucket "$KMS_BUCKET" --arg account "$ACCOUNT_ID" --argjson encrypt "$1" --argjson lock "$2" '
      .backend.type == "s3" and (.backend.config |
        .bucket == $bucket and .key == "changes/terraform.tfstate" and .allowed_account_ids == [$account] and
        (.encrypt // false) == $encrypt and .use_lockfile == $lock)' .terraform/terraform.tfstate > /dev/null ||
    { echo '中止: backend が期待と違います' >&2; return 1; }
}

use_backend && check_backend false true && terraform apply    # 2 to add
```

`中止:` と出たら、先へ進みません。この最初の 1 回なら、設定を見直して上のブロックをやり直します。7-1 より後なら、[途中で止まったとき](#途中で止まったとき)に進みます。
以降の書き込みは、すべて `check_backend` に続けて実行します。

毎回使う観察のコマンドを、関数にしておきます。

```sh
export STATE=changes/terraform.tfstate

show_object() {
  aws s3api head-object --bucket "$KMS_BUCKET" --key "$STATE" \
    --query '{SSE: ServerSideEncryption, KmsKey: SSEKMSKeyId, BucketKey: BucketKeyEnabled, Version: VersionId}'
}
show_versions() {
  aws s3api list-object-versions --bucket "$KMS_BUCKET" --prefix "$STATE" \
    --query 'Versions[?Key==`changes/terraform.tfstate`].[LastModified, VersionId, IsLatest]' --output text
}
show_bucket() {
  aws s3api get-bucket-encryption --bucket "$KMS_BUCKET"
  aws s3api get-bucket-versioning --bucket "$KMS_BUCKET"
}

show_object; show_versions; show_bucket
```

`terraform apply -replace=terraform_data.hold` は、AWS の資源を変えずに、state だけを書き直すために使います。

#### `yes` と答えてよい差分

変えるときも戻すときも、plan が次の表の**変更だけ**のときに `yes` と答えます。件数だけでは判断しません。

| 操作 | 変わってよい資源 | 変わってよい属性 |
| --- | --- | --- |
| 7-2 の `bootstrap` | `aws_s3_bucket_server_side_encryption_configuration.kms` | `sse_algorithm`、`kms_master_key_id`、`bucket_key_enabled` |
| 7-3 の `bootstrap` | 同上 | `bucket_key_enabled` だけ |
| 7-4 の `bootstrap` | `aws_s3_bucket_versioning.state["kms"]` | `status` だけ |
| state の書き直し | `terraform_data.hold` の置換 | — |

- `bootstrap` の資源は、どれも `update in-place` のはずです。`rule` は、中の 1 つを変えるだけでもブロックごと `-` と `+` で表示されることがあるので、値を見比べます。
- 作成、削除、置換、表にない資源や属性の変更が 1 つでもあれば、`no` と答えて止め、[途中で止まったとき](#途中で止まったとき)に進みます。
- `No changes` なら、もうその設定になっています。apply は要りません。

| 基準 | 記録 |
| --- | --- |
| SSE、鍵、Bucket Key | |
| 版の数 | |
| 画面 | `00` の 4 枚（[一覧](#撮る画面)） |

### 7-1. backend の `encrypt`

```sh
# 変える
use_backend -backend-config=encrypt=true && check_backend true true
show_object

check_backend true true && terraform apply    # 差分なし
show_object

check_backend true true && terraform apply -replace=terraform_data.hold
show_object
```

- **見る画面**: `01`
- **戻し方**: 次を実行し、`show_object` が基準と同じか確かめます（`Version` は変わります）。

```sh
# 基準に戻す
use_backend && check_backend false true && terraform apply -replace=terraform_data.hold
show_object
```

| | 記録 |
| --- | --- |
| `init` の後、差分なしの apply の後、書き直した後 | |
| 本番の backend に `encrypt` を足すなら、どう進めるか | |

### 7-2. バケットの既定の暗号化

```sh
# 変える。yes と答える前に「yes と答えてよい差分」の表と見比べる
terraform -chdir=../bootstrap apply -var kms_bucket_sse_algorithm=AES256
show_bucket
show_object

check_backend false true && terraform apply -replace=terraform_data.hold
show_object
```

- **見る画面**: `02` の 2 枚
- **戻し方**: `-var` を付けずに apply すると、既定値に戻ります。[同じ表](#yes-と答えてよい差分)の変更だけか確かめて `yes` と答え、`show_bucket` と `show_object` が基準と同じか見ます。

```sh
# 基準に戻す
terraform -chdir=../bootstrap apply
check_backend false true && terraform apply -replace=terraform_data.hold
show_bucket
show_object
```

| | 記録 |
| --- | --- |
| 既定を変えた直後と、書き直した後 | |
| 変える前に書いた版の、SSE と鍵 | |

前の版は、`show_versions` で出た ID を付けて見ます。

```sh
aws s3api head-object --bucket "$KMS_BUCKET" --key "$STATE" --version-id <版の ID> \
  --query '{SSE: ServerSideEncryption, KmsKey: SSEKMSKeyId}'
```

### 7-3. Bucket Key

```sh
# 変える。yes と答える前に「yes と答えてよい差分」の表と見比べる
terraform -chdir=../bootstrap apply -var kms_bucket_key_enabled=false
show_bucket
show_object

check_backend false true && terraform apply -replace=terraform_data.hold
show_object
```

- **見る画面**: `03` の 2 枚
- **戻し方**: 7-2 と同じコマンドです。表は 7-3 の行を見ます。

| | 記録 |
| --- | --- |
| 既定を変えた直後と、書き直した後 | |
| state 1 個のバケットで、Bucket Key を使う意味はあるか | |

### 7-4. バージョニング

```sh
show_versions

# 変える。yes と答える前に「yes と答えてよい差分」の表と見比べる
terraform -chdir=../bootstrap apply -var kms_bucket_versioning=Suspended
show_bucket

check_backend false true && terraform apply -replace=terraform_data.hold
show_versions
check_backend false true && terraform apply -replace=terraform_data.hold
show_versions
```

- **見る画面**: `04` の 2 枚
- **戻し方**: 7-2 と同じコマンドです。表は 7-4 の行を見ます。戻して書き直した後に `show_versions` をもう一度見て、停止中に書いた版がどうなったかを記録します。

| | 記録 |
| --- | --- |
| 停止中に 2 回書いた後の、版の一覧 | |
| 停止中の書き込みを間違えたとき、どの版まで戻せるか | |
| 有効に戻して書いた後の、版の一覧 | |

### 7-5. ロックなしの同時実行

> [!CAUTION]
> ロックを外した同時実行は、state を壊すことがあります。中身がダミーの、この state だけで試します。

問い 4 と違い、ターミナルは増やしません。A を裏で動かし、**同じターミナル**で B を動かします。A と B の宛先と設定が、必ず同じになります。

```sh
show_hold() {
  terraform state pull | jq -c '{serial, hold: (.resources[] | select(.name == "hold") | .instances[0].attributes.id)}'
}

# 変える
use_backend -backend-config=use_lockfile=false && check_backend false false
show_hold

# A: 3 分かかる apply を裏で動かす
check_backend false false &&
  terraform apply -auto-approve -input=false -no-color -var hold_seconds=180 \
    -replace=terraform_data.hold > local/apply-a.log 2>&1 &
A_PID=$!
```

```sh
tail local/apply-a.log    # Provisioning with 'local-exec' が出るまで、くり返し見る
```

出てから、3 分以内に次へ進みます。

```sh
aws s3 ls "s3://$KMS_BUCKET/changes/"    # 画面 05 も、ここで撮る

# B: A が sleep している間に
check_backend false false && terraform apply -auto-approve -replace=terraform_data.hold
show_hold
```

```sh
# A が終わるのを待つ
wait "$A_PID"; echo "A の終了コード: $?"
tail local/apply-a.log
show_hold
```

A と B の表示に出た `Creation complete` の `id` を、`show_hold` の結果と見比べます。

- **見る画面**: `05`（A が `sleep` している間に撮る）
- **戻し方**: `wait` で A が終わったことを確かめてから、7-1 の「基準に戻す」を実行します。`check_backend false true` が通れば、同じ state でロックが有効に戻っています。

| | 記録 |
| --- | --- |
| 実行前、B の後、A の後の `serial` と `id` | |
| 実際の AWS の資源を作る構成だったら、何が起きるか | |

### 終わったら

```sh
check_backend false true && echo OK
terraform -chdir=../bootstrap plan    # No changes
show_bucket
```

plan に差分があれば、[表](#yes-と答えてよい差分)のどの回の戻し忘れかを確かめ、その回の戻し方を実行します。表にない差分なら、apply せずに[途中で止まったとき](#途中で止まったとき)に進みます。
`bootstrap` の plan では、backend の `encrypt` とロックの戻し忘れは分かりません。それは `check_backend` で見ます。

画面 `06` を撮ります。

### 途中で止まったとき

続きからは再開しません。資源は使い捨てなので、設定も state も直さずに片付け、必要なら最初からやり直します。
apply の失敗、ターミナルの喪失、想定外の差分のどれでも、次の順に進みます。

**1. 書き込みが終わったのを確かめる。** [片付けの手順 1](#1-書き込みが終わったのを確かめる)を実行します。

**2. 結果の記録を手元に残す。** 消すと見られなくなるものを、`local/`（git の対象外）に書き出します。`workload/` で実行します。
新しいターミナルなら、先に[準備](#準備)と同じ変数を設定します。

```sh
{
  aws s3api get-bucket-encryption --bucket "$KMS_BUCKET"
  aws s3api get-bucket-versioning --bucket "$KMS_BUCKET"
  aws s3api head-object --bucket "$KMS_BUCKET" --key changes/terraform.tfstate
  aws s3api list-object-versions --bucket "$KMS_BUCKET" --prefix changes/
} > "local/interrupted-$(date +%Y%m%d-%H%M%S).txt" 2>&1
```

どの回のどこで止まったかも、記録の表に書きます。

**3. 片付ける。** `labs/terraform-s3-backend/` に戻り、[片付け](#片付け)を手順 2 から最後まで進めます。設定は戻しません。

**4. 必要なら、最初からやり直す。** `workload/local/key-arn.txt` を別の名前に変えて残してから（前の鍵の確認に使います）、[バケットと鍵を作る](#バケットと鍵を作る)から始めます。鍵は新しく作られます。

### 撮る画面

設定がどう見えるかを、コンソールの画面で残します。全部で 15 枚です。

- **保存先は、非公開のリポジトリだけ**です。アカウント ID、バケット名、鍵の ARN、ユーザー名が写るので、この公開リポジトリには入れません。
- **撮らない画面**: state の中身（オブジェクトの「開く」「ダウンロード」）、IAM の認証情報、SSO のログイン画面、`terraform output` や `state pull` の結果。
- 手順はコンソールで**見るだけ**です。設定は、コンソールから変えません。
- 撮り始める前に、保存先のフォルダを作り、画面の撮影の保存先をそこに変えます。

```sh
mkdir -p "<非公開のリポジトリ>/terraform-s3-backend/screenshots/$(date +%F)"
```

| ファイル名 | 撮るとき | 画面 | 見る欄 |
| --- | --- | --- | --- |
| `00-base-plain-bucket.png` | 基準 | `plain` バケットのプロパティ | バケットのバージョニング、デフォルトの暗号化 |
| `00-base-kms-bucket.png` | 基準 | `kms` バケットのプロパティ | 同上（暗号化タイプ、鍵、バケットキー） |
| `00-base-kms-key.png` | 基準 | KMS キーの詳細 | ステータス、キーマネージャー、キーポリシー |
| `00-base-object.png` | 基準 | state のオブジェクトのプロパティ | サーバー側の暗号化設定、バージョン ID |
| `01-encrypt-object.png` | 7-1 で書き直した後 | オブジェクトのプロパティ | サーバー側の暗号化設定 |
| `02-default-sse-bucket.png` | 7-2 で変えた後 | `kms` バケットのプロパティ | デフォルトの暗号化 |
| `02-default-sse-object.png` | 7-2 で書き直した後 | オブジェクトのプロパティ | サーバー側の暗号化設定 |
| `03-bucket-key-bucket.png` | 7-3 で変えた後 | `kms` バケットのプロパティ | バケットキー |
| `03-bucket-key-object.png` | 7-3 で書き直した後 | オブジェクトのプロパティ | バケットキー |
| `04-versioning-bucket.png` | 7-4 で変えた後 | `kms` バケットのプロパティ | バケットのバージョニング |
| `04-versioning-versions.png` | 7-4 で 2 回書いた後 | オブジェクトのバージョン | バージョン ID、最終更新日時 |
| `05-no-lock-objects.png` | 7-5 で A が動いている間 | `changes/` のオブジェクト一覧 | オブジェクトの名前 |
| `06-restored-kms-bucket.png` | 全部戻した後 | `kms` バケットのプロパティ | `00-base-kms-bucket.png` と同じか |
| `07-cleanup-buckets.png` | [片付け](#片付け)の後 | バケット一覧を `tfs3l` で絞り込み | 件数 |
| `07-cleanup-kms-key.png` | 片付けの後 | KMS キーの詳細 | ステータス、削除予定日 |

URL の形は次のとおりです。**ログインして確かめたものではないので、開けなければ右の順にたどります。** 画面の言葉も、実際と少し違うことがあります。

| 画面 | URL の形 | たどり方 |
| --- | --- | --- |
| バケットのプロパティ | `https://ap-northeast-1.console.aws.amazon.com/s3/buckets/<バケット名>?region=ap-northeast-1&tab=properties` | S3 → 汎用バケット → バケット名 → プロパティ |
| オブジェクトの一覧 | `https://ap-northeast-1.console.aws.amazon.com/s3/buckets/<バケット名>?region=ap-northeast-1&prefix=changes/` | バケット名 → オブジェクト → `changes/` |
| オブジェクトのプロパティ | `https://ap-northeast-1.console.aws.amazon.com/s3/object/<バケット名>?region=ap-northeast-1&prefix=changes/terraform.tfstate` | 一覧 → `terraform.tfstate` → プロパティ |
| オブジェクトのバージョン | 上と同じ | `terraform.tfstate` → バージョン |
| バケットの一覧 | `https://ap-northeast-1.console.aws.amazon.com/s3/buckets?region=ap-northeast-1` | S3 → 汎用バケット |
| KMS キーの詳細 | `https://ap-northeast-1.console.aws.amazon.com/kms/home?region=ap-northeast-1#/kms/keys/<キー ID>` | KMS → カスタマー管理型のキー → キー ID |

## 片付け

実験を途中でやめたときも、ここを最後まで実行します。`labs/terraform-s3-backend/` から始めます。
新しいターミナルなら、`AWS_PROFILE`、`AWS_REGION`、`PLAIN_BUCKET`、`KMS_BUCKET` を設定し直します（[準備](#準備)と同じ）。

### 1. 書き込みが終わったのを確かめる

7-5 の A を動かしたターミナルが残っていれば、先に `wait "$A_PID"` で待ちます。次に、動いている Terraform を、引数と作業先（`cwd`）つきで並べます。

```sh
pids="$(pgrep terraform)"; code=$?
case $code in
  0) for p in $(echo "$pids"); do
       ps -o pid=,command= -p "$p"
       echo "  cwd: $(lsof -a -p "$p" -d cwd -Fn | sed -n 's/^n//p')"
     done ;;
  1) echo 'Terraform は動いていません' ;;
  *) echo '確かめられません' ;;
esac
```

`-chdir` を付けた Terraform も、`cwd` には移った先が出ます。引数だけで判断せず、`cwd` を見ます。

| 表示 | すること |
| --- | --- |
| `Terraform は動いていません` | 次へ進む |
| `cwd` がすべて、この実験の `bootstrap/`、`workload/`、`naming/` の外 | 別の作業のもの。触らずに次へ進む |
| `cwd` がこの実験の `bootstrap/`、`workload/`、`naming/` のどれか | 終わるのを待ち、もう一度並べる |
| `cwd` が空、`確かめられません`、10 分待っても終わらない | **destroy に進まず**、この実験の持ち主に聞く |

どの場合も、プロセスを `kill` しません。

### 2. 消す前に確かめる

```sh
cd bootstrap
ls backend_override.tf          # 「ない」と出るのが正しい。あれば問い 5 の手順で手元に戻す
terraform state list            # 10 行（資源 8 個と data 2 個）
terraform -chdir=../naming state list   # 何も出ない。出たら naming/ で destroy する（state をなくした場合は、手順 4 で見つける）

terraform output -raw kms_key_arn > ../workload/local/key-arn.txt   # 7 日後の確認に使う

for b in "$PLAIN_BUCKET" "$KMS_BUCKET"; do
  echo "== $b"
  aws s3api list-object-versions --bucket "$b" \
    --query '{Versions: Versions[].Key, DeleteMarkers: DeleteMarkers[].Key}'
done
```

`*.tflock` は、`DeleteMarkers` にあって `Versions` に古い版だけがあるなら、外れたロックの跡です。

ロックが残っていても、手順 1 で書き込みが終わったと確かめてあれば、多くの場合はそのまま消せます。

- **`workload/` のロック**（バケットの中の `*.tflock`）: `bootstrap/` の destroy は、この state を使わないので止まりません。バケットごと消えます。
- **手元の `bootstrap/` の state のロック**: Terraform が終われば外れます。`Error acquiring the state lock` と出たら、まだ動いているものがあるので、手順 1 に戻ります。
- **問い 5 の案 B の途中で止まったとき**: `bootstrap/` の state がバケットにあり、ロックが残ると手元に戻せません。[問い 4-4](#4-4-ロックを外す)の確認をして、`bootstrap/` で `terraform force-unlock <確かめた ID>` を実行してから戻します。

`workload/` は AWS の資源を作らないので、destroy は要りません。

### 3. 消す

```sh
terraform destroy
```

問い 7 の設定を戻していなくても、`-var` なしのまま消せます。バージョニングを停止したままでも、有効に戻す必要はありません
（固定している AWS provider 6.75.0 のコードで確かめたもので、実際の AWS では未確認です）。
`force_destroy = true` なので、残っている版、削除マーカー、ロックファイルもバケットごと消えます。元に戻せません。
KMS キーはすぐには消えず、7 日間の削除待ちになります。

### 4. 消えたことを確かめる

state は、なくすと「何もない」ように見えます。state ではなく、AWS に残っているものを見ます。
1 つずつ実行します。エラーが出たら、確かめられていないので、直してからやり直します。

```sh
aws sts get-caller-identity --query Account --output text    # 検証用アカウント
```

```sh
# この実験の名前で始まるバケット。[] になる。name_prefix を変えたときは、その名前も条件に足す
aws s3api list-buckets --query 'Buckets[?starts_with(Name, `tfs3lab-`) || starts_with(Name, `tfs3l-`)].Name'
```

```sh
# この実験のタグが付いたもの。S3 が出ない
aws resourcegroupstaggingapi get-resources \
  --tag-filters Key=Experiment,Values=terraform-s3-backend \
  --query 'ResourceTagMappingList[].ResourceARN'
```

```sh
# State が PendingDeletion になる
aws kms describe-key --key-id "$(cat ../workload/local/key-arn.txt)" \
  --query 'KeyMetadata.{State: KeyState, DeletionDate: DeletionDate}'
```

- タグの検索は反映が遅れることがあり、消したバケットや削除待ちの鍵が出ることもあります。バケットは `list-buckets` の結果で判断します。
- バケットが残っていたら、[最後の手順](#state-がないのに資源が残っているとき)で消し、この手順をやり直します。

### 5. 削除待ちが終わってから確かめる

`DeletionDate` から、さらに 24 時間ほど遅れることがあります。8 日後を目安に実行します。

```sh
aws kms describe-key --key-id "$(cat ../workload/local/key-arn.txt)"   # NotFoundException
```

### 6. 手元のファイルは残す

state、退避した state、`local/` の記録は、消さずに残します。残った資源に後から気づいたときの手がかりになります。
どれも git の対象外です。アカウント ID が入っているので、共有はしません。

| 確認 | 日時と結果 |
| --- | --- |
| バケットが残っていない（名前とタグの両方で確認） | |
| 鍵が `PendingDeletion`、削除予定日 | |
| 鍵が `NotFoundException` | |
| 実際の費用（Cost Explorer。反映に 1 日ほどかかる） | |

### state がないのに資源が残っているとき

state をなくしたときや、apply が途中で失敗して destroy できないときの手順です。`bootstrap/` で実行します。

**1. 残っているバケットを探す。** [手順 4](#4-消えたことを確かめる) の `list-buckets` とタグの検索で探します。`naming/local/apply.log` があれば見比べます。

**2. 1 個ずつ消す。** 版と削除マーカーもすべて消し、元に戻せません。

```sh
python3 ../scripts/delete_bucket.py <消すバケット名>
```

[`delete_bucket.py`](scripts/delete_bucket.py) は、ログイン中のアカウントとバケットの所有者が `terraform.tfvars` の `account_id` と同じで、`Experiment` タグがこの実験のものであるときだけ消します。
途中で 1 つでも失敗すれば `中止:` と出して止まり、バケットは残ります。原因を直して、もう一度実行します。

作成の途中で失敗したバケットには、タグが付いていないことがあり、スクリプトでは消せません。
その場合は、AWS のコンソールで作成日時と中身を見て、この実験で作った空のバケットだと確かめてから、コンソールで消します。

**3. 鍵を探して、削除待ちにする。**

```sh
aws resourcegroupstaggingapi get-resources --resource-type-filters kms:key \
  --tag-filters Key=Experiment,Values=terraform-s3-backend --query 'ResourceTagMappingList[].ResourceARN'
aws kms describe-key --key-id <鍵の ARN> --query 'KeyMetadata.[Description, KeyState, CreationDate]'
aws kms schedule-key-deletion --key-id <鍵の ARN> --pending-window-in-days 7
echo <鍵の ARN> > ../workload/local/key-arn.txt
```

終わったら、[手順 4](#4-消えたことを確かめる) に戻ります。

## 参考

- [Terraform: S3 backend](https://developer.hashicorp.com/terraform/language/backend/s3)
- [Terraform: force-unlock](https://developer.hashicorp.com/terraform/cli/commands/force-unlock)
- [Amazon S3: バケットの既定の暗号化](https://docs.aws.amazon.com/AmazonS3/latest/userguide/bucket-encryption.html)
- [AWS KMS: キーの削除](https://docs.aws.amazon.com/kms/latest/developerguide/deleting-keys.html)
- [Terraform AWS provider: aws_s3_bucket](https://registry.terraform.io/providers/hashicorp/aws/latest/docs/resources/s3_bucket)
