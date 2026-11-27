"""Exercise runner orchestration with a simulated AWS CLI."""
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
AWS = r'''#!/usr/bin/env python3
import json, os, re, sys
args = sys.argv[1:]
service, action = args[:2]
with open(os.environ["AWS_TRACE"], "a") as out:
    out.write(json.dumps(args) + "\n")
if (service, action) == ("sts", "get-caller-identity"):
    print("123456789012")
elif (service, action) == ("cloudformation", "describe-stacks") and "StackStatus" in " ".join(args):
    name = args[args.index("--stack-name") + 1]
    print("ROLLBACK_COMPLETE" if name == os.environ.get("ROLLBACK_STACK") else "CREATE_COMPLETE")
elif (service, action) == ("cloudformation", "describe-stacks"):
    key = re.search("OutputKey=='([^']+)'", " ".join(args))[1]
    print({"Console":"i-console", "Relay":"i-relay", "Beacon":"i-beacon"}.get(key, key.lower()))
elif (service, action) == ("ssm", "describe-instance-information"):
    print("Online")
elif (service, action) == ("ssm", "send-command"):
    print("fake-command")
elif (service, action) == ("ssm", "get-command-invocation"):
    query = args[args.index("--query") + 1]
    if query == "Status":
        print("Failed" if os.environ.get("FAIL_SSM") else "Success")
    elif query == "StandardErrorContent":
        print("simulated install failure")
    elif args[args.index("--instance-id") + 1] == "i-console":
        print(open(os.environ["TEST_CA"]).read())
'''


@unittest.skipUnless(shutil.which("jq"), "requires jq")
class DeployTest(unittest.TestCase):
    def run_workflow(self, fail=False, account="123456789012", region="us-east-1", rollback="", cidr=""):
        with TemporaryDirectory() as directory:
            work = Path(directory)
            cli = work / "aws"
            cli.write_text(AWS)
            cli.chmod(0o755)
            subprocess.run(["bash", "scripts/tls.sh", str(work / "tls")], cwd=ROOT,
                           check=True, capture_output=True)
            log = work / "trace"
            env = dict(os.environ, PATH=f"{work}:{os.environ['PATH']}", AWS_REGION=region,
                       EXPECTED_ACCOUNT=account, ARTIFACT_BUCKET="test-artifacts",
                       GITHUB_SHA="a"*40, AWS_TRACE=str(log), TEST_CA=str(work / "tls/ca.pem"),
                       FAIL_SSM="1" if fail else "", CFN_ROLE_ARN="", ROLLBACK_STACK=rollback,
                       CONSOLE_ALLOWED_CIDR=cidr)
            run = subprocess.run(["bash", "scripts/deploy.sh"], cwd=ROOT, env=env,
                                 capture_output=True, text=True, timeout=15)
            lines = log.read_text().splitlines() if log.exists() else []
            return run, [json.loads(line) for line in lines]

    def test_remote_deployment_and_verification_order(self):
        run, log = self.run_workflow()
        self.assertEqual(run.returncode, 0, run.stderr)
        stacks = [a[a.index("--stack-name") + 1] for a in log if a[:2] == ["cloudformation", "deploy"]]
        self.assertEqual(stacks, ["packetquay-foundation", "packetquay-database", "packetquay-nodes"])
        commands = [a for a in log if a[:2] == ["ssm", "send-command"]]
        self.assertEqual([a[3] for a in commands], ["i-relay", "i-console", "i-beacon", "i-console", "i-beacon"])
        self.assertIn("beacon.py", " ".join(commands[-1]))
        self.assertIn("verified commit", run.stdout)

    def test_failed_install_stops_before_smoke_test(self):
        run, log = self.run_workflow(fail=True)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("simulated install failure", run.stderr)
        self.assertEqual(sum(a[:2] == ["ssm", "send-command"] for a in log), 1)
        self.assertNotIn("verified commit", run.stdout)

    def test_remote_installs_receive_the_region(self):
        run, log = self.run_workflow(region="eu-west-2")
        self.assertEqual(run.returncode, 0, run.stderr)
        installs = [a for a in log if a[:2] == ["ssm", "send-command"] and "install.sh" in " ".join(a)]
        self.assertEqual(len(installs), 3)
        for command in installs:
            self.assertIn("AWS_DEFAULT_REGION='eu-west-2'", " ".join(command))

    def test_failed_first_create_is_removed_before_retry(self):
        run, log = self.run_workflow(rollback="packetquay-database")
        self.assertEqual(run.returncode, 0, run.stderr)
        calls = [(a[1], a[a.index("--stack-name") + 1]) for a in log
                 if a[0] == "cloudformation" and a[1] in {"delete-stack", "deploy"}]
        self.assertEqual(calls.index(("delete-stack", "packetquay-database")) + 1,
                         calls.index(("deploy", "packetquay-database")))
        self.assertEqual(sum(a[1] == "delete-stack" for a in log if a[0] == "cloudformation"), 1)

    @staticmethod
    def overrides(log, stack):
        deploy = next(a for a in log if a[:2] == ["cloudformation", "deploy"]
                      and a[a.index("--stack-name") + 1] == f"packetquay-{stack}")
        return deploy[deploy.index("--parameter-overrides") + 1:]

    def test_nodes_stack_receives_the_pinned_ami(self):
        run, log = self.run_workflow()
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("Ami=ami-0aacbf72109c53c0c", self.overrides(log, "nodes"))

    def test_console_port_stays_closed_without_an_allowed_client(self):
        run, log = self.run_workflow()
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("ConsoleClientCidr=", self.overrides(log, "foundation"))
        self.assertIn("443 closed to the internet", run.stdout)
        self.assertNotIn("ExposeConsole", " ".join(self.overrides(log, "nodes")))

    def test_console_is_reachable_only_from_the_allowed_cidr(self):
        run, log = self.run_workflow(cidr="100.15.16.19/32")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("ConsoleClientCidr=100.15.16.19/32", self.overrides(log, "foundation"))
        self.assertIn("(443 allowed from 100.15.16.19/32)", run.stdout)
        self.assertIn("PublicSubnet=publicsubnet", self.overrides(log, "nodes"))

    def test_open_or_wide_client_ranges_are_rejected_before_changes(self):
        for cidr in ("0.0.0.0/0", "0.0.0.0/32", "10.0.0.0/16", "100.15.16.19", "100.15.16.19/32; rm -rf /"):
            with self.subTest(cidr):
                run, log = self.run_workflow(cidr=cidr)
                self.assertNotEqual(run.returncode, 0)
                self.assertEqual(len(log), 0)

    def test_malformed_region_is_rejected_before_changes(self):
        run, log = self.run_workflow(region="us-east-1'; touch /tmp/x; '")
        self.assertNotEqual(run.returncode, 0)
        self.assertEqual(len(log), 0)

    def test_unexpected_account_stops_before_changes(self):
        run, log = self.run_workflow(account="000000000000")
        self.assertNotEqual(run.returncode, 0)
        self.assertEqual(len(log), 1)
