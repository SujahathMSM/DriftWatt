"""Export a frozen development fold from the verified DVC snapshot. Run with ops."""

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

from driftwatt.clock import DAY, cutoff
from driftwatt.design import COLUMNS, Design
from driftwatt.features import History
from driftwatt.training_data import FIRST, STARTS, WINDOW, manifest, readings

ROOT = Path(".runtime/cloud/input")


def main():
    history = History(readings(test=False))
    origin = STARTS[-1]
    rows = []
    for kind, first, last in [
        ("train", FIRST + 7 * DAY, origin - 2 * DAY),
        ("validation", origin, origin + (WINDOW - 1) * DAY),
        ("batch", origin + WINDOW * DAY, origin + WINDOW * DAY),
    ]:
        design = Design.create(history, first, last)
        as_of = cutoff(origin) if kind == "train" else datetime.max.replace(tzinfo=UTC)
        for row, x in zip(design.rows, design.x, strict=True):
            label = None if kind == "batch" else history.select("INDO", row.valid_time, as_of)
            if kind != "batch" and not label:
                raise ValueError("Missing eligible label")
            rows.append(
                [
                    kind,
                    int(row.valid_time.timestamp()),
                    int(cutoff(row.target).timestamp()),
                    int(max(item.available_at for item in row.inputs.values()).timestamp()),
                    int(label.available_at.timestamp()) if label else None,
                    label.value if label else None,
                    *x.tolist(),
                ]
            )
    ROOT.mkdir(parents=True, exist_ok=True)
    data = {
        "columns": COLUMNS,
        "snapshot": hashlib.sha256(manifest(False).read_bytes()).hexdigest(),
        "policy": json.loads(Path("ops/policy.json").read_bytes()),
        "rows": rows,
    }
    path = ROOT / "fold.json"
    path.write_bytes(json.dumps(data, allow_nan=False, separators=(",", ":")).encode())
    print(len(rows), "rows", path, hashlib.sha256(path.read_bytes()).hexdigest())


if __name__ == "__main__":
    main()
