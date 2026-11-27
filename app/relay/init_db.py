"""Initialize the lab login using the RDS-managed administrator credential."""
import json
import os
import subprocess
import sys
from pathlib import Path

import psycopg
from psycopg import sql


def secret(arn):
    data = subprocess.check_output([
        "aws", "secretsmanager", "get-secret-value", "--secret-id", arn,
        "--query", "SecretString", "--output", "text",
    ])
    return json.loads(data)


def main():
    admin = secret(os.environ["PQ_ADMIN_SECRET"])
    application = secret(os.environ["PQ_APP_SECRET"])
    with psycopg.connect(
        host=os.environ["PQ_DB_HOST"], dbname="packetquay", user=admin["username"],
        password=admin["password"], sslmode="verify-full",
        sslrootcert=os.environ["PQ_DB_CA"], connect_timeout=5,
    ) as conn:
        conn.execute("""
            DO $$ BEGIN
                IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'pq_app') THEN
                    CREATE ROLE pq_app LOGIN;
                END IF;
            END $$;
            GRANT pq_app TO CURRENT_USER;
            CREATE SCHEMA IF NOT EXISTS packetquay AUTHORIZATION pq_app;
            ALTER ROLE pq_app IN DATABASE packetquay SET search_path TO packetquay;
        """)
        conn.execute(sql.SQL("ALTER ROLE pq_app PASSWORD {}").format(sql.Literal(application["password"])))
    return application["password"]


if __name__ == "__main__":
    try:
        password = main()
        temporary = Path("/etc/packetquay/relay.env.new")
        temporary.write_text(
            f'PQ_DB_PASSWORD={password}\nPQ_DB_HOST={os.environ["PQ_DB_HOST"]}\n'
            f'PQ_DB_CA={os.environ["PQ_DB_CA"]}\n', encoding="utf-8",
        )
        temporary.chmod(0o600)
        temporary.replace("/etc/packetquay/relay.env")
    except Exception as error:
        # Keep cloud command logs free of SQL details and credential values.
        sys.exit(f"PostgreSQL initialization failed: {type(error).__name__}")
