#!/usr/bin/env python3
"""問い 4-3: apply を自分の子として起動し、ロックができた後に強制終了する。

子の PID は、親が回収（wait）するまで使い回されない。回収するのは Popen の poll / wait だけで、
kill / send_signal は送る直前に poll し、もう終わっていれば何も送らない。どれもこのスレッドからだけ呼ぶ。
そのため、シグナルを送る相手は、このスクリプトが起動した子だけになる。
"""

import argparse
import json
import queue
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

WORKLOAD = Path(__file__).resolve().parent.parent / "workload"
# 強制終了の後、残った sleep が自然に終わるまでの時間にもなるので、短くする
HOLD_SECONDS = 30
READY = "Provisioning with 'local-exec'"


class Failure(Exception):
    pass


def lock_object():
    """init 済みの backend の設定から、ロックのオブジェクトの場所を読む。"""
    path = WORKLOAD / ".terraform" / "terraform.tfstate"
    try:
        backend = json.loads(path.read_text())["backend"]
        if backend["type"] != "s3":
            raise Failure("backend が s3 ではありません")
        return backend["config"]["bucket"], backend["config"]["key"] + ".tflock"
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise Failure(f"backend の設定を読めません。先に terraform init を実行してください: {error!r}")


def start_reader(child):
    lines = queue.Queue()

    def read():
        for line in child.stdout:
            print(line, end="", flush=True)
            lines.put(line)
        lines.put(None)

    thread = threading.Thread(target=read, daemon=True)
    thread.start()
    return lines, thread


def wait_until_ready(lines, timeout):
    """この terraform がロックを取り、sleep を始めるまで待つ。"""
    deadline = time.monotonic() + timeout
    while True:
        try:
            line = lines.get(timeout=max(0, deadline - time.monotonic()))
        except queue.Empty:
            raise Failure(f"{timeout} 秒待っても、apply が sleep まで進みませんでした")
        if line is None:
            raise Failure("強制終了する前に、terraform が終わりました")
        if READY in line:
            return


def kill_apply(timeout):
    bucket, key = lock_object()
    child = subprocess.Popen(
        ["terraform", "apply", "-auto-approve", "-input=false", "-no-color",
         "-var", f"hold_seconds={HOLD_SECONDS}", "-replace=terraform_data.hold"],
        cwd=WORKLOAD, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )
    try:
        lines, reader = start_reader(child)
        wait_until_ready(lines, timeout)
        head = subprocess.run(
            ["aws", "s3api", "head-object", "--bucket", bucket, "--key", key],
            stdout=subprocess.DEVNULL, timeout=HOLD_SECONDS,
        )
        if head.returncode != 0:
            raise Failure("ロックのオブジェクトを確かめられませんでした")
        child.kill()
        if child.wait() != -signal.SIGKILL:
            raise Failure("強制終了する前に、terraform が終わりました")
    except KeyboardInterrupt:
        # 端末の Ctrl-C は terraform にも届いている。2 回目を送ると強制終了になるので、待つだけにする
        child.wait()
        raise
    except BaseException:
        if child.poll() is None:
            print("terraform を通常の手順で止めます", file=sys.stderr)
            child.send_signal(signal.SIGINT)
            child.wait()
        raise

    # 出力が閉じなければ、止めた子とは別に terraform 本体が残っている（exec しない起動用の殻だった）
    reader.join(timeout=5)
    if reader.is_alive():
        raise Failure("terraform 本体が残っています。mise which terraform で本体の場所を確かめてください")
    print(f"terraform（PID {child.pid}）を強制終了しました。残った sleep は、{HOLD_SECONDS} 秒以内に自然に終わります。")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--timeout", type=float, default=120, help="apply が sleep に進むまで待つ秒数")
    try:
        kill_apply(parser.parse_args().timeout)
    except (Failure, OSError, subprocess.SubprocessError) as error:
        print(f"失敗: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
