#!/bin/sh
# Wait for Postgres, then run the container's command.
set -e

python - <<'PY'
import os, sys, time
import psycopg

for attempt in range(60):
    try:
        psycopg.connect(
            dbname=os.environ.get("POSTGRES_DB", "killer_sudoku"),
            user=os.environ.get("POSTGRES_USER", "killer"),
            password=os.environ.get("POSTGRES_PASSWORD", "killer"),
            host=os.environ.get("POSTGRES_HOST", "localhost"),
            port=os.environ.get("POSTGRES_PORT", "5432"),
            connect_timeout=2,
        ).close()
        break
    except psycopg.OperationalError:
        print("waiting for postgres...", flush=True)
        time.sleep(1)
else:
    sys.exit("postgres did not become available")
PY

exec "$@"
