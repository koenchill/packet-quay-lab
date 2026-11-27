"""Guard installer settings that only fail on a real node."""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]


class InstallScriptTest(unittest.TestCase):
    def unit(self, name):
        text = (ROOT / "scripts/install.sh").read_text()
        match = re.search(rf"{name}\.service <<'EOF'\n(.*?)\nEOF", text, re.S)
        self.assertIsNotNone(match, name)
        return match.group(1)

    def test_relay_can_probe_for_an_absent_libpq_client_certificate(self):
        # With ProtectHome=true, libpq fails on "Permission denied" for ~/.postgresql/postgresql.crt.
        unit = self.unit("packetquay-relay")
        self.assertIn("ProtectHome=read-only", unit)
        self.assertNotIn("ProtectHome=true", unit)

    def test_nginx_does_not_open_stdout_directly(self):
        # nginx fails to start under systemd with: open() "/dev/stdout" failed (6: No such device or address)
        config = (ROOT / "app/console/nginx.conf").read_text()
        self.assertNotIn("/dev/stdout", config)
        self.assertNotIn("/dev/stderr", config)

    def test_services_recover_when_dependencies_start_late(self):
        for name in ("packetquay-relay", "packetquay-console"):
            with self.subTest(name):
                unit = self.unit(name)
                self.assertIn("RestartSec=5", unit)
                self.assertIn("StartLimitIntervalSec=0", unit)


if __name__ == "__main__":
    unittest.main()
