"""Bounded local fallback for a Windows host with no reachable Kubernetes context."""

import json
import os
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

from driftwatt.clock import LONDON
from driftwatt.operations import db
from driftwatt.operations.monitoring import settings

ROOT = Path(".runtime")
STOP = ROOT / "stop"
SCHEDULE = {
    "score": "00:45",
    "drift": "02:15",
    "retrain": "03:15",
    "ingest": "07:45",
    "weather": "08:00",
    "forecast": "09:00",
    "backup": "04:30",
}


def backup(today: str) -> None:
    from driftwatt.operations.backup import copy_registry

    directory = ROOT / "backups"
    directory.mkdir(exist_ok=True)
    part = directory / (today + ".part")
    subprocess.run([os.environ["DW_DUMP"], "-Fc", "-f", str(part)], check=True, timeout=300)
    subprocess.run(
        [os.environ["DW_RESTORE"], "-l", str(part)],
        check=True,
        stdout=subprocess.DEVNULL,
        timeout=120,
    )
    part.replace(directory / (today + ".dump"))
    copy_registry(Path("artifacts/registry"), directory / today)
    with db.connect() as conn:
        db.event(conn, "backup", datetime.fromisoformat(today).date(), True, {})


def main() -> None:
    state = ROOT / "run.json"
    if not state.exists():
        start = datetime.now(UTC)
        state.write_text(
            json.dumps(
                {"start": start.isoformat(), "until": (start + timedelta(days=32)).isoformat()}
            ),
            encoding="utf8",
        )
    meta = json.loads(state.read_bytes())
    until = datetime.fromisoformat(meta["until"])
    start = datetime.fromisoformat(meta["start"])
    retry: dict[str, float] = {}
    server = None
    monitors = settings(os.environ["PGPASSWORD"])
    processes: dict[str, subprocess.Popen[bytes]] = {}
    safe = {k: v for k, v in os.environ.items() if not k.startswith(("PG", "DRIFTWATT", "DW_"))}
    worker_env = {
        **safe,
        "DRIFTWATT_DSN": os.environ["DRIFTWATT_DSN"],
        "DRIFTWATT_COMMIT": os.environ["DRIFTWATT_COMMIT"],
    }
    try:
        while datetime.now(UTC) < until and not STOP.exists():
            for name, (command, env) in monitors.items():
                if name in processes and processes[name].poll() is None:
                    continue
                if time.monotonic() < retry.get(name, 0):
                    continue
                retry[name] = time.monotonic() + 300
                try:
                    with (ROOT / (name + ".log")).open("ab") as log:
                        processes[name] = subprocess.Popen(
                            command, env={**safe, **env}, stdout=log, stderr=log
                        )
                except OSError as exc:
                    print(name, type(exc).__name__, flush=True)
            if server is None or server.poll() is not None:
                server = subprocess.Popen(
                    [
                        sys.executable,
                        "-m",
                        "uvicorn",
                        "driftwatt.operations.api:app",
                        "--host",
                        "127.0.0.1",
                        "--port",
                        "18761",
                        "--no-access-log",
                    ],
                    env={**safe, "DRIFTWATT_DSN": os.environ["DW_READ_DSN"]},
                )
            now = datetime.now(LONDON)
            day = now.date()
            try:
                with db.connect() as conn:
                    done = {
                        row[0]
                        for row in conn.execute(
                            "SELECT DISTINCT job FROM dw_events WHERE day=%s AND ok", (day,)
                        )
                    }
                for job, at in SCHEDULE.items():
                    due = datetime.fromisoformat(f"{day}T{at}").replace(tzinfo=LONDON)
                    if (
                        job in done
                        or due < start
                        or now < due
                        or time.monotonic() < retry.get(job, 0)
                    ):
                        continue
                    if job in {"weather", "ingest"} and now.hour >= 9:
                        continue
                    retry[job] = time.monotonic() + 900
                    print(now.isoformat(), job, flush=True)
                    if job == "backup":
                        backup(str(day))
                    else:
                        subprocess.run(
                            [sys.executable, "-m", "driftwatt.operations.jobs", job],
                            check=True,
                            timeout=1500,
                            env=worker_env,
                        )
            except Exception as exc:
                print(datetime.now(UTC).isoformat(), type(exc).__name__, flush=True)
            time.sleep(15)
    finally:
        for process in processes.values():
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=20)
        if server and server.poll() is None:
            server.terminate()
            server.wait(timeout=20)


if __name__ == "__main__":
    main()
