"""Atomic, append-only snapshots. Replaying the same file is a no-op."""

from dataclasses import asdict
from datetime import date
from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb

from driftwatt.validation import Reading


def initialise(conn: psycopg.Connection[tuple[object, ...]]) -> None:
    with conn.transaction():
        conn.execute(Path(__file__).with_name("schema.sql").read_text(encoding="utf-8"))


def store(
    conn: psycopg.Connection[tuple[object, ...]],
    digest: str,
    target: date,
    mode: str,
    payload: dict[str, object],
    rows: list[Reading],
) -> bool:
    with conn.transaction(), conn.cursor() as cur:
        cur.execute(
            "INSERT INTO driftwatt_snapshot (digest, target, mode, raw_payload) "
            "VALUES (%s, %s, %s, %s) ON CONFLICT (digest) DO NOTHING",
            (digest, target, mode, Jsonb(payload)),
        )
        if cur.rowcount == 0:
            return False
        cur.executemany(
            """INSERT INTO driftwatt_reading
               (digest, series, valid_time, value, available_at, ingested_at, period, nominal_at)
               VALUES (%(digest)s, %(series)s, %(valid_time)s, %(value)s, %(available_at)s,
                       %(ingested_at)s, %(period)s, %(nominal_at)s)""",
            [{"digest": digest, **asdict(row)} for row in rows],
        )
        return True
