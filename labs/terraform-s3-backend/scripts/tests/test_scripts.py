"""terraform と aws を偽物に差し替えて、2 つのスクリプトを確かめる。AWS には接続しない。"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent
ACCOUNT = "111122223333"
READY = "terraform_data.hold: Provisioning with 'local-exec'..."

FAKE_TERRAFORM = f"""#!{sys.executable}
import os, pathlib, signal, subprocess, sys, time
mode, work = os.environ["FAKE_MODE"], pathlib.Path(os.environ["FAKE_DIR"])
if mode == "wrapper" and "FAKE_INNER" not in os.environ:
    # exec せずに本体を子として動かす、起動用の殻
    sys.exit(subprocess.call([sys.executable, __file__, *sys.argv[1:]], env={{**os.environ, "FAKE_INNER": "1"}}))
def stop(*_):
    (work / "interrupted").touch()
    sys.exit(1)
signal.signal(signal.SIGINT, stop)
(work / f"pid-{{os.environ.get('FAKE_NAME', 'target')}}").write_text(str(os.getpid()))
if mode == "exit-early":
    sys.exit(1)
if mode != "silent":
    print({READY!r}, flush=True)
if mode == "exit-after-ready":
    sys.exit(0)
time.sleep(12 if mode == "wrapper" else 60)
"""

FAKE_AWS = f"""#!{sys.executable}
import json, os, pathlib, sys, time
operation, work = sys.argv[2], pathlib.Path(os.environ["FAKE_DIR"])
params = json.loads(sys.argv[sys.argv.index("--cli-input-json") + 1]) if "--cli-input-json" in sys.argv else {{}}
with open(work / "calls.jsonl", "a") as log:
    log.write(json.dumps([operation, params]) + "\\n")
time.sleep(float(os.environ.get("FAKE_AWS_DELAY", 0)))
target = os.environ.get("FAKE_FAIL", "")
if target in (operation, f"{{operation}}:{{params.get('VersionId')}}"):
    sys.exit(254)
print(json.loads(os.environ.get("FAKE_RESPONSES", "{{}}")).get(operation, ""))
"""


class ScriptTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        self.bin = self.root / "bin"
        for directory in ("bin", "bootstrap", "workload/.terraform"):
            (self.root / directory).mkdir(parents=True)
        shutil.copytree(SCRIPTS, self.root / "scripts", ignore=shutil.ignore_patterns("tests", "__pycache__"))
        for name, body in (("terraform", FAKE_TERRAFORM), ("aws", FAKE_AWS)):
            (self.bin / name).write_text(body)
            (self.bin / name).chmod(0o755)

    def env(self, **extra):
        # PATH を偽物だけにして、本物の terraform と aws が呼ばれないようにする
        return {"PATH": str(self.bin), "FAKE_DIR": str(self.root), **extra}

    def run_script(self, name, *args, **env):
        return subprocess.run([sys.executable, str(self.root / "scripts" / name), *args],
                              env=self.env(**env), capture_output=True, text=True, timeout=50)

    def calls(self):
        log = self.root / "calls.jsonl"
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


def alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False


class KillApplyTest(ScriptTest):
    def setUp(self):
        super().setUp()
        config = {"backend": {"type": "s3", "config": {"bucket": "example", "key": "case/terraform.tfstate"}}}
        (self.root / "workload/.terraform/terraform.tfstate").write_text(json.dumps(config))

    def kill_apply(self, mode, *args, **env):
        return self.run_script("kill_apply.py", *args, FAKE_MODE=mode, **env)

    def pid(self, name="target"):
        return int((self.root / f"pid-{name}").read_text())

    def test_kills_only_its_own_child(self):
        # 同じコマンドで動く、別の作業の terraform
        other = subprocess.Popen(
            [str(self.bin / "terraform"), "apply", "-auto-approve", "-input=false", "-no-color",
             "-var", "hold_seconds=30", "-replace=terraform_data.hold"],
            env=self.env(FAKE_MODE="normal", FAKE_NAME="other"), stdout=subprocess.PIPE, text=True)
        self.addCleanup(other.stdout.close)
        self.addCleanup(other.wait)
        self.addCleanup(other.kill)
        self.assertIn(READY, other.stdout.readline())

        result = self.kill_apply("normal")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(alive(self.pid()))
        self.assertIsNone(other.poll())
        self.assertFalse((self.root / "interrupted").exists())
        self.assertEqual([call[0] for call in self.calls()], ["head-object"])

    def test_fails_when_terraform_ends_before_ready(self):
        self.assertEqual(self.kill_apply("exit-early").returncode, 1)
        self.assertEqual(self.calls(), [])

    def test_fails_when_terraform_ends_before_kill(self):
        result = self.kill_apply("exit-after-ready", FAKE_AWS_DELAY="1")
        self.assertEqual(result.returncode, 1)
        self.assertIn("強制終了する前に", result.stderr)

    def test_stops_gently_when_lock_is_not_confirmed(self):
        self.assertEqual(self.kill_apply("normal", FAKE_FAIL="head-object").returncode, 1)
        self.assertTrue((self.root / "interrupted").exists())
        self.assertFalse(alive(self.pid()))

    def test_stops_gently_on_timeout(self):
        self.assertEqual(self.kill_apply("silent", "--timeout", "2").returncode, 1)
        self.assertTrue((self.root / "interrupted").exists())
        self.assertFalse(alive(self.pid()))

    def test_fails_when_child_was_only_a_wrapper(self):
        result = self.kill_apply("wrapper")
        self.assertEqual(result.returncode, 1)
        self.assertIn("本体が残っています", result.stderr)

    def test_does_not_start_without_backend(self):
        (self.root / "workload/.terraform/terraform.tfstate").unlink()
        self.assertEqual(self.kill_apply("normal").returncode, 1)
        self.assertFalse((self.root / "pid-target").exists())


class DeleteBucketTest(ScriptTest):
    RESPONSES = {
        "get-caller-identity": {"Account": ACCOUNT},
        "get-bucket-tagging": {"TagSet": [{"Key": "Experiment", "Value": "terraform-s3-backend"}]},
        "list-object-versions": {
            "Versions": [{"Key": "a b", "VersionId": "v1"}, {"Key": "file://x", "VersionId": "v2"}],
            "DeleteMarkers": [{"Key": "a b", "VersionId": "m1"}],
        },
    }

    def setUp(self):
        super().setUp()
        self.tfvars = self.root / "bootstrap/terraform.tfvars"
        self.tfvars.write_text(f'account_id = "{ACCOUNT}"\nexpires_on = "2027-01-31"\n')
        # README が「消さずに残す」としている手元のファイル
        self.records = [self.root / name for name in (
            "bootstrap/terraform.tfstate", "bootstrap/terraform.tfstate.lost",
            "bootstrap/terraform.tfstate.before-migrate", "naming/local/apply.log", "workload/local/key-arn.txt")]
        for path in self.records:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(path.name)

    def delete(self, fail="", **responses):
        (self.root / "calls.jsonl").unlink(missing_ok=True)
        merged = {key: value if isinstance(value, str) else json.dumps(value)
                  for key, value in {**self.RESPONSES, **responses}.items()}
        return self.run_script("delete_bucket.py", "lab-bucket", FAKE_FAIL=fail, FAKE_RESPONSES=json.dumps(merged))

    def assert_records_kept(self):
        for path in self.records:
            self.assertEqual(path.read_text(), path.name)

    def assert_stopped(self, result, last):
        """0 以外で終わり、last より後の操作を呼んでいない。"""
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(self.calls()[-1][0], last)
        self.assert_records_kept()

    def test_deletes_every_version_then_the_bucket(self):
        result = self.delete()
        self.assertEqual(result.returncode, 0, result.stderr)
        owner = {"Bucket": "lab-bucket", "ExpectedBucketOwner": ACCOUNT}
        self.assertEqual(self.calls(), [
            ["get-caller-identity", {}],
            ["head-bucket", owner],
            ["get-bucket-tagging", owner],
            ["list-object-versions", owner],
            ["delete-object", {"Key": "a b", "VersionId": "v1", **owner}],
            ["delete-object", {"Key": "file://x", "VersionId": "v2", **owner}],
            ["delete-object", {"Key": "a b", "VersionId": "m1", **owner}],
            ["delete-bucket", owner],
        ])
        self.assert_records_kept()

    def test_deletes_an_empty_bucket(self):
        self.assertEqual(self.delete(**{"list-object-versions": ""}).returncode, 0)
        self.assertEqual(self.calls()[-1][0], "delete-bucket")

    def test_stops_at_the_first_failed_command(self):
        for operation in ("get-caller-identity", "head-bucket", "get-bucket-tagging", "list-object-versions",
                          "delete-object", "delete-bucket"):
            with self.subTest(operation):
                self.assert_stopped(self.delete(fail=operation), operation)

    def test_stops_when_a_later_object_fails(self):
        self.assert_stopped(self.delete(fail="delete-object:v2"), "delete-object")
        self.assertEqual(self.calls()[-1][1]["VersionId"], "v2")

    def test_stops_on_unexpected_answers(self):
        cases = [
            ("get-caller-identity", {"Account": "000000000000"}),
            ("get-caller-identity", ""),
            ("get-bucket-tagging", {"TagSet": [{"Key": "Experiment", "Value": "other"}]}),
            ("get-bucket-tagging", {"TagSet": []}),
            ("get-bucket-tagging", ""),
            ("list-object-versions", "{broken"),
            ("list-object-versions", {"Versions": [{"Key": "a"}]}),
        ]
        for operation, answer in cases:
            with self.subTest(operation, answer=answer):
                self.assert_stopped(self.delete(**{operation: answer}), operation)

    def test_calls_nothing_without_a_known_account(self):
        for content in ("", 'account_id = "1234"\n', f'account_id = "{ACCOUNT}"\n' * 2):
            with self.subTest(content):
                self.tfvars.write_text(content)
                self.assertEqual(self.delete().returncode, 1)
                self.assertEqual(self.calls(), [])


if __name__ == "__main__":
    unittest.main()
