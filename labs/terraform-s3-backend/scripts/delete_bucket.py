#!/usr/bin/env python3
"""state をなくして destroy できないバケットを、版と削除マーカーごと消す。元に戻せない。

アカウント、所有者、タグ、版の一覧、オブジェクトの削除のどれかに失敗したら、その場で 0 以外で終わる。
"""

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

TFVARS = Path(__file__).resolve().parent.parent / "bootstrap" / "terraform.tfvars"
EXPERIMENT = "terraform-s3-backend"


class Failure(Exception):
    pass


def aws(service, operation, **params):
    """AWS CLI を 1 回呼ぶ。失敗したら例外にする。"""
    # 値は JSON で渡す。キーが - や file:// で始まっても、別の意味に取られない
    command = ["aws", service, operation, "--output", "json", "--cli-input-json", json.dumps(params)]
    result = subprocess.run(command, stdout=subprocess.PIPE, text=True, env={**os.environ, "AWS_PAGER": ""})
    if result.returncode != 0:
        raise Failure(f"{operation} に失敗しました")
    try:
        return json.loads(result.stdout) if result.stdout.strip() else {}
    except ValueError:
        raise Failure(f"{operation} の結果を読めません")


def expected_account():
    try:
        found = re.findall(r'^\s*account_id\s*=\s*"([0-9]{12})"', TFVARS.read_text(), re.MULTILINE)
    except OSError as error:
        raise Failure(f"検証用アカウントの ID を読めません: {error}")
    if len(found) != 1:
        raise Failure(f"{TFVARS} の account_id が 1 つに決まりません")
    return found[0]


def delete_bucket(name):
    account = expected_account()
    if aws("sts", "get-caller-identity").get("Account") != account:
        raise Failure("ログイン中のアカウントが、検証用アカウントではありません")

    bucket = {"Bucket": name, "ExpectedBucketOwner": account}
    aws("s3api", "head-bucket", **bucket)
    tags = {tag["Key"]: tag["Value"] for tag in aws("s3api", "get-bucket-tagging", **bucket)["TagSet"]}
    if tags.get("Experiment") != EXPERIMENT:
        raise Failure("この実験のタグがありません")

    listed = aws("s3api", "list-object-versions", **bucket)
    versions = (listed.get("Versions") or []) + (listed.get("DeleteMarkers") or [])
    for version in versions:
        aws("s3api", "delete-object", Key=version["Key"], VersionId=version["VersionId"], **bucket)
    aws("s3api", "delete-bucket", **bucket)
    print(f"{name} と、中の版 {len(versions)} 個を消しました。")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bucket", help="消すバケットの名前")
    try:
        delete_bucket(parser.parse_args().bucket)
    except (Failure, OSError, KeyError, TypeError) as error:
        print(f"中止: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
