"""Check the saved evaluation without fitting, selecting or updating any model."""

import csv
import hashlib
import json
from datetime import datetime, timedelta
from math import isclose, sqrt
from pathlib import Path
from statistics import fmean
from zoneinfo import ZoneInfo

ROOT = Path("data/processed/phase3")
LONDON = ZoneInfo("Europe/London")


def require(condition, detail):
    if not condition:
        raise ValueError(detail)


def audit(stage):
    folder = ROOT / stage
    with (folder / "forecasts.csv").open(newline="", encoding="utf8") as stream:
        rows = list(csv.DictReader(stream))
    keys = [datetime.fromisoformat(row["utc"]) for row in rows]
    require(keys == sorted(set(keys)), "Duplicate or unordered periods")
    for instant, row in zip(keys, rows, strict=True):
        local = instant.astimezone(LONDON)
        limit = datetime.fromisoformat(row["cutoff"])
        expected = (local - timedelta(days=1)).replace(hour=9, minute=0, fold=0)
        require(expected == limit, "Invalid cutoff")
        if row["ndf"]:
            require(datetime.fromisoformat(row["ndf_published"]) <= limit, "Late benchmark")
    scores = json.loads((folder / "metrics.json").read_bytes())["overall"]
    for subset, models in scores.items():
        sample = [row for row in rows if subset == "all" or row["ndf"]]
        for name, result in models.items():
            actual = [float(row["actual"]) for row in sample]
            errors = [float(row[name]) - a for row, a in zip(sample, actual, strict=True)]
            recomputed = {
                "mae": fmean(map(abs, errors)),
                "rmse": sqrt(fmean(e * e for e in errors)),
                "bias": fmean(errors),
                "n": len(sample),
                "mape_pct": 100 * fmean(abs(e) / a for e, a in zip(errors, actual, strict=True)),
            }
            for key, val in recomputed.items():
                require(isclose(result[key], val, abs_tol=1e-7), f"{name} {key} differs")
    if stage == "test":
        start = datetime(2026, 9, 1, tzinfo=LONDON).astimezone(keys[0].tzinfo)
        end = datetime(2026, 12, 1, tzinfo=LONDON).astimezone(keys[0].tzinfo)
        require(keys[0] == start and keys[-1] + timedelta(minutes=30) == end, "Incomplete quarter")
        require(
            all(b - a == timedelta(minutes=30) for a, b in zip(keys, keys[1:], strict=False)),
            "Missing half hour",
        )
        receipt = json.loads((folder / "receipt.json").read_bytes())
        for key, path in (
            ("freeze", Path("artifacts/phase3/freeze.json")),
            ("test", Path("data/snapshots/phase3/test.json")),
            ("predictions", folder / "forecasts.csv"),
        ):
            require(hashlib.sha256(path.read_bytes()).hexdigest() == receipt[key], f"{key} changed")
        with (folder / "shap.csv").open(newline="", encoding="utf8") as stream:
            for row, attrs in zip(rows, csv.DictReader(stream), strict=True):
                require(attrs.pop("utc") == row["utc"], "SHAP order mismatch")
                require(
                    abs(sum(map(float, attrs.values())) - float(row["xgboost"])) < 0.25,
                    "SHAP reconstruction failed",
                )
        worst = max(rows, key=lambda r: abs(float(r["actual"]) - float(r["pytorch"])))
        print(
            "Largest PyTorch error",
            worst["utc"],
            "actual",
            worst["actual"],
            "predicted",
            worst["pytorch"],
        )
    print(stage, len(rows), "periods verified")


if __name__ == "__main__":
    audit("validation")
    audit("test")
