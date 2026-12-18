"""Check a real backup in a disposable database and exercise loopback HTTP."""

import os
import sqlite3
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from statistics import quantiles
from time import perf_counter
from urllib.error import HTTPError
from urllib.request import ProxyHandler, build_opener
from uuid import uuid4

import psycopg

from driftwatt.operations.backup import copy_registry


def drill(folder: Path) -> None:
    name = "qa_" + uuid4().hex
    dump = str(folder / "snapshot.dump")
    subprocess.run([os.environ["DW_DUMP"], "-Fc", "-f", dump], check=True)
    subprocess.run([os.environ["DW_CREATEDB"], name], check=True)
    try:
        subprocess.run([os.environ["DW_RESTORE"], "-e", "-d", name, dump], check=True)
        with psycopg.connect(dbname=name) as restored:
            tables = restored.execute(
                "SELECT count(*) FROM pg_tables WHERE schemaname='public'"
            ).fetchone()
            assert tables and tables[0] >= 5
            print("Restored tables", tables[0])
        with psycopg.connect(os.environ["DW_READ_DSN"], dbname=name) as reader:
            reader.execute("SELECT target FROM dw_forecasts LIMIT 1")
            try:
                reader.execute("DELETE FROM dw_forecasts WHERE false")
            except psycopg.errors.InsufficientPrivilege:
                reader.rollback()
                print("Reader write denied as expected")
            else:
                raise AssertionError("Reader can modify forecasts")
    finally:
        subprocess.run([os.environ["DW_DROPDB"], name], check=True)
    copy_registry(Path("artifacts/registry"), folder)
    with closing(sqlite3.connect(folder / "tracking.db")) as copied:
        versions = copied.execute("select count(*) from model_versions").fetchone()[0]
        assert versions >= 3
        source = Path("artifacts/registry/files")
        for path in source.rglob("*"):
            if path.is_file():
                assert (
                    path.read_bytes() == (folder / "files" / path.relative_to(source)).read_bytes()
                )
        print("Verified copied registry and files", versions, "versions")


def request(i: int) -> float:
    path, expected = [
        ("/readyz", 200),
        ("/metrics", 200),
        ("/v1/forecasts/2026-02-29", 422),
        ("/v1/scores/1990-01-01", 404),
        ("/healthz", 200),
        ("/openapi.json", 200),
    ][i % 6]
    start = perf_counter()
    try:
        response = build_opener(ProxyHandler({})).open("http://127.0.0.1:18761" + path, timeout=8)
    except HTTPError as exc:
        response = exc
    with response:
        assert response.status == expected
        body = response.read()
        assert b"password=" not in body and b"Traceback" not in body
    return (perf_counter() - start) * 1000


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        drill(Path(tmp))
    with ThreadPoolExecutor(max_workers=8) as pool:
        elapsed = list(pool.map(request, range(120)))
    print("120 HTTP checks passed. P95 ms", round(quantiles(elapsed, n=20)[-1], 2))
