"""Signal Relay, the private ingestion and readback API."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import os
import re
import socket
import sqlite3

EVENT_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
LOG = logging.getLogger("packetquay")


class EventStore:
    def __init__(self, sqlite_path=None):
        self.sqlite_path = sqlite_path
        self.param = "?" if sqlite_path else "%s"

    def connect(self):
        if self.sqlite_path:
            return sqlite3.connect(self.sqlite_path, timeout=3)
        import psycopg
        return psycopg.connect(
            host=os.environ["PQ_DB_HOST"], dbname="packetquay", user="pq_app",
            password=os.environ["PQ_DB_PASSWORD"], sslmode="verify-full",
            sslrootcert=os.environ["PQ_DB_CA"], connect_timeout=3,
            options="-c statement_timeout=4000",
        )

    def query(self, sql, args=(), fetch=False):
        with closing(self.connect()) as connection:
            with connection:
                result = connection.execute(sql, args)
                return result.fetchone() if fetch else result.rowcount

    def initialize(self):
        self.query("CREATE TABLE IF NOT EXISTS events (id TEXT PRIMARY KEY, received_at TEXT NOT NULL)")

    def put(self, event_id):
        timestamp = datetime.now(timezone.utc).isoformat()
        return self.query(
            f"INSERT INTO events VALUES ({self.param}, {self.param}) ON CONFLICT (id) DO NOTHING",
            (event_id, timestamp),
        ) == 1

    def get(self, event_id):
        row = self.query(f"SELECT id, received_at FROM events WHERE id = {self.param}", (event_id,), True)
        return dict(zip(("id", "received_at"), row)) if row else None

    def ready(self):
        self.query("SELECT id FROM events LIMIT 1", fetch=True)


def make_handler(store):
    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            self.request.settimeout(5)
            super().setup()

        def log_message(self, message, *args):
            LOG.info("%s %s", self.client_address[0], message % args)

        def reply(self, status, payload):
            body = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == "/healthz":
                self.reply(200, {"status": "ok", "service": "Signal Relay"})
                return
            if self.path == "/readyz":
                try:
                    store.ready()
                except Exception as exc:
                    LOG.warning("Database readiness failed: %s", type(exc).__name__)
                    self.reply(503, {"error": "database unavailable"})
                else:
                    self.reply(200, {"status": "ready"})
                return
            prefix = "/events/"
            event_id = self.path[len(prefix):]
            if not self.path.startswith(prefix) or not EVENT_ID.fullmatch(event_id):
                self.reply(404, {"error": "not found"})
                return
            try:
                event = store.get(event_id)
            except Exception as exc:
                LOG.warning("Database read failed: %s", type(exc).__name__)
                self.reply(503, {"error": "database unavailable"})
                return
            self.reply(200, event) if event else self.reply(404, {"error": "event not found"})

        def do_POST(self):
            if self.path != "/events":
                self.reply(404, {"error": "not found"})
                return
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 1024:
                    raise ValueError
                payload = json.loads(self.rfile.read(size))
                event_id = payload.get("id") if isinstance(payload, dict) else None
                if not isinstance(event_id, str) or not EVENT_ID.fullmatch(event_id):
                    raise ValueError
            except (ValueError, TimeoutError, socket.timeout):
                # socket.timeout is not TimeoutError before Python 3.10 (Amazon Linux 2023 uses 3.9).
                self.reply(400, {"error": "expected a valid event id in a JSON object"})
                return
            try:
                created = store.put(event_id)
            except Exception as exc:
                LOG.warning("Database write failed: %s", type(exc).__name__)
                self.reply(503, {"error": "database unavailable"})
                return
            self.reply(201 if created else 200, {"id": event_id, "created": created})

    return Handler


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--bind", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--sqlite", help="Local verification database path")
    parser.add_argument("--init-only", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    store = EventStore(args.sqlite)
    if args.init_only or args.sqlite:
        store.initialize()
    if not args.init_only:
        with ThreadingHTTPServer((args.bind, args.port), make_handler(store)) as server:
            server.serve_forever()


if __name__ == "__main__":
    main()
