"""Optional integration against an isolated real PostgreSQL server."""
from contextlib import closing
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from test_pipeline import load, relay


@unittest.skipUnless(os.getenv("PACKETQUAY_TEST_POSTGRES") == "1", "requires disposable PostgreSQL with TLS")
class PostgresTest(unittest.TestCase):
    def test_repeat_bootstrap_and_persistence(self):
        import psycopg

        init_db = load("init_db", "app/relay/init_db.py")
        with patch.dict(os.environ, {"PQ_ADMIN_SECRET": "admin", "PQ_APP_SECRET": "app"}), patch.object(
            init_db, "secret", side_effect=lambda name: {
                "username": "pqadmin" if name == "admin" else "pq_app",
                "password": "localtestpassword",
            }
        ):
            password = init_db.main()
            with patch.dict(os.environ, {"PQ_DB_PASSWORD": password}):
                store = relay.EventStore()
                store.initialize()
                try:
                    self.assertTrue(store.put("postgres-test"))
                    original = store.get("postgres-test")
                    self.assertEqual(init_db.main(), password)
                    store.initialize()
                    self.assertFalse(store.put("postgres-test"))
                    self.assertEqual(store.get("postgres-test"), original)
                    with closing(store.connect()) as conn:
                        self.assertTrue(conn.execute(
                            "SELECT ssl FROM pg_stat_ssl WHERE pid = pg_backend_pid()"
                        ).fetchone()[0])
                    with patch.dict(os.environ, {"PQ_DB_HOST": "wrong.packetquay.example.test"}):
                        with self.assertRaises(psycopg.OperationalError):
                            store.connect()
                finally:
                    store.query("DELETE FROM events WHERE id = %s", ("postgres-test",))
