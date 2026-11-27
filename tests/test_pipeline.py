import importlib.util
import json
from pathlib import Path
import ssl
import subprocess
from tempfile import TemporaryDirectory
import threading
import unittest
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


relay = load("relay", "app/relay/relay.py")
beacon = load("beacon", "app/beacon/beacon.py")


class PipelineTest(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.store = relay.EventStore(str(self.root / "test.sqlite"))
        self.store.initialize()
        self.http, self.url = self.serve(self.store)

    def serve(self, store, tls=None):
        server = relay.ThreadingHTTPServer(("127.0.0.1", 0), relay.make_handler(store))
        if tls:
            server.socket = tls.wrap_socket(server.socket, server_side=True)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        def cleanup():
            server.shutdown()
            server.server_close()
            thread.join()

        self.addCleanup(cleanup)
        return server, f"{'https' if tls else 'http'}://127.0.0.1:{server.server_port}"

    def post(self, payload):
        return urlopen(Request(
            f"{self.url}/events", json.dumps(payload).encode(),
            {"Content-Type": "application/json"},
        ), timeout=3)

    def test_round_trip_and_restart(self):
        saved = beacon.verify(self.url, self.url, event_id="beacon-restart")
        reopened = relay.EventStore(self.store.sqlite_path)
        reopened.initialize()
        self.assertEqual(reopened.get(saved["id"]), saved)

    def test_duplicate_preserves_receipt(self):
        with self.post({"id": "beacon-duplicate"}) as response:
            self.assertEqual(response.status, 201)
        first = self.store.get("beacon-duplicate")
        with self.post({"id": "beacon-duplicate"}) as response:
            self.assertEqual(response.status, 200)
            self.assertFalse(json.load(response)["created"])
        self.assertEqual(self.store.get(first["id"]), first)

    def test_rejects_invalid_events(self):
        for bad in ({}, [], {"id": "a/b"}, {"id": "x" * 70}, {"id": "x" * 1100}):
            with self.subTest(bad=bad), self.assertRaises(HTTPError) as error:
                self.post(bad)
            self.assertEqual(error.exception.code, 400)

    def test_missing_event(self):
        with self.assertRaises(HTTPError) as error:
            urlopen(f"{self.url}/events/missing", timeout=3)
        self.assertEqual(error.exception.code, 404)

    def test_database_fault_preserves_liveness(self):
        Path(self.store.sqlite_path).unlink()
        with urlopen(f"{self.url}/healthz", timeout=3) as response:
            self.assertEqual(response.status, 200)
        with self.assertRaises(HTTPError) as error:
            urlopen(f"{self.url}/readyz", timeout=3)
        self.assertEqual(error.exception.code, 503)

    def test_certificate_trust_and_hostname(self):
        tls_dir = self.root / "tls"
        command = ["bash", str(ROOT / "scripts/tls.sh"), str(tls_dir)]
        subprocess.run(command, check=True, capture_output=True)
        cert = tls_dir / "server.pem"
        before = cert.read_bytes()
        subprocess.run(command, check=True, capture_output=True)
        self.assertEqual(before, cert.read_bytes())
        self.assertFalse((tls_dir / "ca.key").exists())
        self.assertEqual((tls_dir / "server.key").stat().st_mode & 0o777, 0o600)
        subprocess.run([
            "openssl", "verify", "-CAfile", str(tls_dir / "ca.pem"),
            "-verify_hostname", "console.packetquay.example.test", str(cert),
        ], check=True, capture_output=True)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cert, tls_dir / "server.key")
        _, url = self.serve(self.store, context)
        for client in (ssl.create_default_context(), ssl.create_default_context(cafile=tls_dir / "ca.pem")):
            with self.assertRaises(URLError) as error:
                urlopen(url + "/healthz", context=client, timeout=3)
            self.assertIsInstance(error.exception.reason, ssl.SSLCertVerificationError)
