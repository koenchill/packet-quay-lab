"""HTTP edge cases for Signal Relay and Python compatibility with the AWS nodes."""
import ast
import http.client
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
import threading
import unittest

from test_pipeline import ROOT, relay

JSON = {"Content-Type": "application/json"}


class RelayHttpTest(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        store = relay.EventStore(str(Path(work.name) / "events.sqlite"))
        store.initialize()
        self.server = relay.ThreadingHTTPServer(("127.0.0.1", 0), relay.make_handler(store))
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()

        def cleanup():
            self.server.shutdown()
            self.server.server_close()
            thread.join()

        self.addCleanup(cleanup)

    def request(self, method, path, body=None, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)
        try:
            connection.request(method, path, body, headers or {})
            response = connection.getresponse()
            response.read()
            return response.status
        finally:
            connection.close()

    def test_invalid_post_bodies_return_400(self):
        cases = {
            "malformed json": b"{nope",
            "non utf-8": b"\xff\xfe\x00",
            "json array": b"[1]",
            "numeric id": b'{"id":5}',
            "trailing newline in id": b'{"id":"a\\n"}',
            "non ascii digit": '{"id":"\u0663"}'.encode(),
            "empty body": b"",
            "oversize": b"x" * 2000,
        }
        for name, body in cases.items():
            with self.subTest(name):
                self.assertEqual(self.request("POST", "/events", body, JSON), 400)

    def test_invalid_content_length_returns_400(self):
        for value in ("-5", "abc"):
            with self.subTest(value):
                self.assertEqual(self.request("POST", "/events", None, {"Content-Length": value}), 400)

    def test_routing_edges(self):
        self.assertEqual(self.request("POST", "/events", b'{"id":"edge-1"}', JSON), 201)
        expected = {
            ("GET", "/events/edge-1"): 200,
            ("GET", "/events/edge-1?x=1"): 404,
            ("GET", "/events/edge-1/"): 404,
            ("GET", "/events/../etc/passwd"): 404,
            ("GET", "/nope"): 404,
            ("POST", "/healthz"): 404,
            ("PUT", "/events"): 501,
            ("DELETE", "/events/edge-1"): 501,
        }
        for (method, path), status in expected.items():
            with self.subTest(method=method, path=path):
                body = b"{}" if method in {"POST", "PUT"} else None
                self.assertEqual(self.request(method, path, body, JSON if body else None), status)

    def test_stalled_upload_gets_400_instead_of_a_dropped_connection(self):
        with socket.create_connection(("127.0.0.1", self.server.server_port), timeout=10) as client:
            client.sendall(b'POST /events HTTP/1.1\r\nHost: relay\r\nContent-Length: 100\r\n\r\n{"id"')
            status_line = client.recv(200).split(b"\r\n")[0]
        self.assertIn(b" 400 ", status_line)


class PythonCompatibilityTest(unittest.TestCase):
    def test_sources_parse_on_amazon_linux_2023_python(self):
        # AL2023 ships Python 3.9 as the system python3.
        for path in ROOT.glob("app/**/*.py"):
            with self.subTest(path=path.name):
                ast.parse(path.read_text(encoding="utf-8"), feature_version=(3, 9))


if __name__ == "__main__":
    unittest.main()
