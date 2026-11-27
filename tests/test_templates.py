"""Static guarantees about the stack templates that CloudFormation lint cannot express."""
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


def load(name):
    return json.loads((ROOT / "infra" / f"{name}.json").read_text())["Resources"]


class NetworkTemplateTest(unittest.TestCase):
    def test_console_always_runs_in_the_public_subnet_with_an_elastic_ip(self):
        nodes = load("nodes")
        console = nodes["Console"]["Properties"]
        self.assertEqual(console["SubnetId"], {"Ref": "PublicSubnet"})
        self.assertEqual(console["PrivateIpAddress"], "10.42.0.10")
        eip = nodes["ConsoleIp"]
        self.assertEqual(eip["Type"], "AWS::EC2::EIP")
        self.assertNotIn("Condition", eip)
        self.assertEqual(eip["Properties"]["InstanceId"], {"Ref": "Console"})

    def test_public_subnet_routes_to_the_internet_gateway_and_app_subnet_does_not(self):
        foundation = load("foundation")

        def default_route(table):
            routes = [r["Properties"] for r in foundation.values()
                      if r["Type"] == "AWS::EC2::Route" and r["Properties"]["RouteTableId"] == {"Ref": table}
                      and r["Properties"]["DestinationCidrBlock"] == "0.0.0.0/0"]
            self.assertEqual(len(routes), 1, table)
            return routes[0]

        self.assertIn("GatewayId", default_route("PublicRoutes"))
        self.assertIn("NatGatewayId", default_route("AppRoutes"))
        associations = {r["Properties"]["SubnetId"]["Ref"]: r["Properties"]["RouteTableId"]["Ref"]
                        for r in foundation.values() if r["Type"] == "AWS::EC2::SubnetRouteTableAssociation"}
        self.assertEqual(associations["PublicSubnet"], "PublicRoutes")
        self.assertEqual(associations["AppSubnet"], "AppRoutes")

    def test_only_the_console_group_can_be_opened_to_a_client_cidr(self):
        foundation = load("foundation")
        ingress = {name: r["Properties"] for name, r in foundation.items()
                   if r["Type"] == "AWS::EC2::SecurityGroupIngress"}
        public = {name: p for name, p in ingress.items() if "CidrIp" in p}
        self.assertEqual(list(public), ["OperatorToConsole"])
        rule = public["OperatorToConsole"]
        self.assertEqual(rule["GroupId"], {"Ref": "ConsoleGroup"})
        self.assertEqual((rule["FromPort"], rule["ToPort"]), (443, 443))
        self.assertEqual(foundation["OperatorToConsole"]["Condition"], "HasConsoleClientCidr")

    def test_client_cidr_parameter_rejects_open_ranges(self):
        import re
        template = json.loads((ROOT / "infra/foundation.json").read_text())
        pattern = re.compile(template["Parameters"]["ConsoleClientCidr"]["AllowedPattern"])
        for ok in ("", "100.15.16.19/32", "203.0.113.0/24"):
            self.assertTrue(pattern.fullmatch(ok), ok)
        for bad in ("0.0.0.0/0", "10.0.0.0/16", "100.15.16.19", "100.15.16.19/33"):
            self.assertFalse(pattern.fullmatch(bad), bad)


if __name__ == "__main__":
    unittest.main()
