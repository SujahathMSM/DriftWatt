"""Content-addressed JSON snapshots for local offline replay."""

import json
from dataclasses import asdict
from datetime import date, datetime
from hashlib import sha256
from pathlib import Path
from typing import Any

from driftwatt.clock import utc
from driftwatt.sources import Response


def encode(value: Any) -> bytes:
    def iso(item: Any) -> str:
        if isinstance(item, date | datetime):
            return item.isoformat()
        raise TypeError(type(item).__name__)

    return json.dumps(value, sort_keys=True, default=iso, allow_nan=False).encode()


def save(
    target: date, mode: str, responses: dict[str, Response], root: Path = Path("data/raw")
) -> Path:
    payload = encode(
        {"target": target, "mode": mode, "sources": {k: asdict(v) for k, v in responses.items()}}
    )
    folder = root / target.isoformat()
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (sha256(payload).hexdigest() + ".json")
    if not path.exists():
        with path.open("xb") as stream:
            stream.write(payload)
    return path


def load(path: Path) -> tuple[date, str, dict[str, Response]]:
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != path.stem:
        raise ValueError("Snapshot checksum mismatch")
    obj = json.loads(raw)
    return (
        date.fromisoformat(obj["target"]),
        obj["mode"],
        {
            key: Response(record["url"], utc(record["ingested_at"]), record["body"])
            for key, record in obj["sources"].items()
        },
    )
