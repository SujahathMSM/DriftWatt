"""PostgreSQL is the transactional source of truth for serving and releases."""

import os
from datetime import date
from pathlib import Path
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

type DB = psycopg.Connection[tuple[Any, ...]]


def connect() -> DB:
    if not os.getenv("DRIFTWATT_DSN"):
        raise psycopg.OperationalError("Missing connection configuration")
    return psycopg.connect(
        os.environ["DRIFTWATT_DSN"],
        connect_timeout=4,
        options="-c statement_timeout=60000 -c timezone=UTC",
    )


def initialise(conn: DB) -> None:
    from driftwatt.storage import initialise as base

    base(conn)
    conn.execute(Path(__file__).with_name("schema.sql").read_text(encoding="utf8"))


def event(conn: DB, job: str, day: date, ok: bool, details: dict[str, Any]) -> None:
    conn.execute(
        "INSERT INTO dw_events(job,day,ok,details) VALUES(%s,%s,%s,%s)",
        (job, day, ok, Jsonb(details)),
    )


def active(conn: DB) -> str:
    row = conn.execute("SELECT active FROM dw_releases ORDER BY id DESC LIMIT 1").fetchone()
    return str(row[0]) if row else "weekly"


def release(conn: DB, version: str, action: str, info: dict[str, Any]) -> None:
    conn.execute("SELECT pg_advisory_xact_lock(64414)")
    prior = active(conn)
    if version == prior:
        raise ValueError("Release already active")
    conn.execute(
        "INSERT INTO dw_releases(active,prior,action,metadata) VALUES(%s,%s,%s,%s)",
        (version, prior, action, Jsonb(info)),
    )


def rollback(conn: DB) -> str:
    conn.execute("SELECT pg_advisory_xact_lock(64414)")
    row = conn.execute("SELECT prior,action FROM dw_releases ORDER BY id DESC LIMIT 1").fetchone()
    if not row or row[1] == "rollback":
        raise ValueError("No release awaiting rollback")
    release(conn, row[0], "rollback", {})
    return str(row[0])
