"""Ingest one GB settlement date, or replay an existing raw capture."""

import argparse
import json
import os
from collections import Counter
from dataclasses import asdict
from datetime import date
from pathlib import Path

import psycopg

from driftwatt.clock import cutoff, periods
from driftwatt.snapshots import encode, load, save
from driftwatt.sources import collect
from driftwatt.storage import initialise, store
from driftwatt.validation import validate


def process(path: Path, postgres: bool = False) -> None:
    target, mode, sources = load(path)
    rows = validate(target, mode, sources)
    folder = Path("data/processed") / target.isoformat()
    folder.mkdir(parents=True, exist_ok=True)
    result = folder / path.name
    result.write_bytes(encode([asdict(item) for item in rows]))
    counts = Counter(r.series for r in rows)
    print(f"Validated {target} ({len(periods(target))} settlement periods) -> {result}")
    if mode != "inputs":
        print(f"INDO {counts['INDO']}")
    if mode != "actual":
        limit = cutoff(target)
        eligible = sum(r.series == "weighted" and r.available_at <= limit for r in rows)
        print(f"NDF {counts['NDF']}/{len(periods(target))} at {limit.isoformat()}")
        print(f"Weighted temperature hours {counts['weighted']}, verified by cutoff {eligible}")
        print("Weather data by Open-Meteo.com https://open-meteo.com/ (population weighted)")
    print(f"Contains BMRS data © Elexon Limited copyright and database right {target.year}.")
    if postgres:
        with psycopg.connect(os.environ["DRIFTWATT_DSN"]) as conn:
            created = store(conn, path.stem, target, mode, json.loads(path.read_bytes()), rows)
        print("Inserted snapshot" if created else "Snapshot already stored")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("init-db")
    fetch = sub.add_parser("fetch")
    fetch.add_argument("target", type=date.fromisoformat)
    fetch.add_argument("--mode", choices=["actual", "inputs", "all"], default="all")
    replay = sub.add_parser("replay")
    replay.add_argument("path", type=Path)
    for command in (fetch, replay):
        command.add_argument("--postgres", action="store_true")
    args = parser.parse_args()
    if (args.action == "init-db" or args.postgres) and not os.getenv("DRIFTWATT_DSN"):
        parser.error("Set DRIFTWATT_DSN to a dedicated PostgreSQL database")
    if args.action == "init-db":
        with psycopg.connect(os.environ["DRIFTWATT_DSN"]) as conn:
            initialise(conn)
        print("PostgreSQL schema ready")
        return
    if args.action == "fetch":
        path = save(args.target, args.mode, collect(args.target, args.mode))
        print(f"Captured {path}", flush=True)
    else:
        path = args.path
    process(path, args.postgres)


if __name__ == "__main__":
    main()
