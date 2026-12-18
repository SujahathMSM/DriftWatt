import os
from datetime import UTC, date, datetime
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql

from driftwatt.storage import initialise, store
from driftwatt.validation import Reading


@pytest.mark.postgres
def test_atomic_ingestion_and_replay():
    dsn = os.getenv("DRIFTWATT_TEST_DSN")
    if not dsn:
        pytest.skip("Requires DRIFTWATT_TEST_DSN")
    target = date(2025, 1, 1)
    now = datetime(2025, 1, 1, tzinfo=UTC)
    row = Reading("INDO", now, 25000, now, now, 1)
    with psycopg.connect(dsn) as conn, conn.transaction(force_rollback=True):
        schema = sql.Identifier("test_" + uuid4().hex)
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
        conn.execute(sql.SQL("SET LOCAL search_path TO {}").format(schema))
        initialise(conn)
        initialise(conn)
        assert store(conn, "a" * 64, target, "actual", {}, [row])
        assert not store(conn, "a" * 64, target, "actual", {}, [row])
        with pytest.raises(psycopg.errors.UniqueViolation):
            store(conn, "b" * 64, target, "actual", {}, [row, row])
        assert conn.execute("SELECT count(*) FROM driftwatt_snapshot").fetchone() == (1,)
        assert conn.execute("SELECT count(*) FROM driftwatt_reading").fetchone() == (1,)
