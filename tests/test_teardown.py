"""Exercise teardown ordering with a simulated AWS CLI."""
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
AWS = r'''#!/usr/bin/env python3
import json, os, sys
args = sys.argv[1:]
service, action = args[:2]
with open(os.environ["AWS_TRACE"], "a") as out:
    out.write(json.dumps(args) + "\n")
if (service, action) == ("sts", "get-caller-identity"):
    print("123456789012")
elif (service, action) == ("cloudformation", "describe-stacks"):
    name = args[args.index("--stack-name") + 1]
    sys.exit(0 if name.split("-", 1)[1] not in os.environ.get("MISSING", "").split(",") else 255)
elif (service, action) == ("cloudformation", "wait"):
    name = args[args.index("--stack-name") + 1]
    sys.exit(255 if name == os.environ.get("FAIL_STACK") else 0)
'''


class TeardownTest(unittest.TestCase):
    def run_teardown(self, account="123456789012", missing="", fail_stack=""):
        with TemporaryDirectory() as directory:
            work = Path(directory)
            cli = work / "aws"
            cli.write_text(AWS)
            cli.chmod(0o755)
            log = work / "trace"
            env = dict(os.environ, PATH=f"{work}:{os.environ['PATH']}", AWS_REGION="us-east-1",
                       EXPECTED_ACCOUNT=account, AWS_TRACE=str(log), MISSING=missing,
                       FAIL_STACK=fail_stack)
            run = subprocess.run(["bash", "scripts/teardown.sh"], cwd=ROOT, env=env,
                                 capture_output=True, text=True, timeout=15)
            return run, [json.loads(line) for line in log.read_text().splitlines()]

    @staticmethod
    def deleted(log):
        return [a[a.index("--stack-name") + 1] for a in log if a[:2] == ["cloudformation", "delete-stack"]]

    def test_stacks_are_deleted_in_reverse_dependency_order(self):
        run, log = self.run_teardown()
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(self.deleted(log), ["packetquay-nodes", "packetquay-database", "packetquay-foundation"])

    def test_missing_stacks_are_skipped(self):
        run, log = self.run_teardown(missing="nodes,database")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(self.deleted(log), ["packetquay-foundation"])
        self.assertIn("Skipping packetquay-nodes", run.stdout)

    def test_failed_deletion_stops_before_dependencies(self):
        run, log = self.run_teardown(fail_stack="packetquay-database")
        self.assertNotEqual(run.returncode, 0)
        self.assertEqual(self.deleted(log), ["packetquay-nodes", "packetquay-database"])
        self.assertIn("Deletion of packetquay-database failed", run.stderr)

    def test_unexpected_account_stops_before_changes(self):
        run, log = self.run_teardown(account="000000000000")
        self.assertNotEqual(run.returncode, 0)
        self.assertEqual(len(log), 1)


if __name__ == "__main__":
    unittest.main()
