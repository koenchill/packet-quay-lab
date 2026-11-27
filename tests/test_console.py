"""Optional real NGINX proxy and browser-facing HTTPS checks."""
from pathlib import Path
import os
import socket
import ssl
import subprocess
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener, HTTPSHandler

from test_pipeline import ROOT, beacon, relay


@unittest.skipUnless(os.getenv("PACKETQUAY_TEST_NGINX"), "requires an NGINX binary")
class ConsoleIntegrationTest(unittest.TestCase):
    def test_console_proxy_and_tls(self):
        with TemporaryDirectory() as directory:
            work = Path(directory)
            store = relay.EventStore(str(work / "events.sqlite"))
            store.initialize()
            server = relay.ThreadingHTTPServer(("127.0.0.1", 0), relay.make_handler(store))
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            nginx = None
            try:
                subprocess.run(["bash", str(ROOT / "scripts/tls.sh"), str(work / "tls")],
                               check=True, capture_output=True)
                with socket.socket() as sock:
                    sock.bind(("127.0.0.1", 0))
                    port = sock.getsockname()[1]
                nginx_binary = os.environ["PACKETQUAY_TEST_NGINX"]
                mime = os.getenv("PACKETQUAY_MIME_TYPES", "/etc/nginx/mime.types")
                config = (ROOT / "app/console/nginx.conf").read_text()
                config = (config.replace("worker_processes auto", "worker_processes 1")
                          .replace("/run/packetquay-console.pid", str(work / "nginx.pid"))
                          .replace("/etc/nginx/mime.types", mime)
                          .replace("/etc/packetquay/tls", str(work / "tls"))
                          .replace("/opt/packetquay/app/console", str(ROOT / "app/console"))
                          .replace("listen 443", f"listen 127.0.0.1:{port}")
                          .replace("relay.packetquay.example.test:8080", f"127.0.0.1:{server.server_port}"))
                conf = work / "nginx.conf"
                conf.write_text(config)
                command = [nginx_binary, "-p", directory, "-c", str(conf)]
                subprocess.run(command + ["-t"], check=True, capture_output=True)
                nginx = subprocess.Popen(command + ["-g", "daemon off;"], stdout=subprocess.DEVNULL,
                                         stderr=subprocess.DEVNULL)
                ca = str(work / "tls/ca.pem")
                tls = ssl.create_default_context(cafile=ca)
                opener = build_opener(ProxyHandler({}), HTTPSHandler(context=tls))
                host = "console.packetquay.example.test"
                url = f"https://{host}:{port}"
                getaddrinfo = socket.getaddrinfo

                def test_dns(name, *args, **kwargs):
                    return getaddrinfo("127.0.0.1" if name == host else name, *args, **kwargs)

                with patch("socket.getaddrinfo", side_effect=test_dns), patch.dict(
                    os.environ, {"NO_PROXY": f"{host},127.0.0.1", "no_proxy": f"{host},127.0.0.1"}
                ):
                    for attempt in range(30):
                        try:
                            with opener.open(url + "/", timeout=2) as response:
                                self.assertIn(b"Quay Console", response.read())
                            break
                        except OSError:
                            if attempt == 29 or nginx.poll() is not None:
                                raise
                            threading.Event().wait(.1)
                    with opener.open(url + "/console.js", timeout=2) as response:
                        self.assertIn("javascript", response.headers["Content-Type"])
                    with opener.open(url + "/", timeout=2) as response:
                        self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")
                        self.assertIn("default-src 'self'", response.headers["Content-Security-Policy"])
                    for hidden in ("/nginx.conf", "/index.html/", "/.git/config"):
                        with self.assertRaises(HTTPError, msg=hidden) as hidden_error:
                            opener.open(url + hidden, timeout=2)
                        self.assertEqual(hidden_error.exception.code, 404)
                    saved = beacon.verify(f"http://127.0.0.1:{server.server_port}", url, ca)
                    self.assertEqual(saved, store.get(saved["id"]))
                    with self.assertRaises(HTTPError) as error:
                        opener.open(Request(url + "/events/" + saved["id"], data=b"{}"), timeout=2)
                    self.assertEqual(error.exception.code, 403)
            finally:
                if nginx and nginx.poll() is None:
                    nginx.terminate()
                    nginx.wait(timeout=5)
                server.shutdown()
                server.server_close()
                thread.join()
