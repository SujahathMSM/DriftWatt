"""Period-level audit trail and comparisons on the same settlement periods."""

from __future__ import annotations

import csv
import json
from collections import defaultdict
from collections.abc import Sequence
from hashlib import sha256
from math import sqrt
from pathlib import Path
from statistics import fmean
from typing import TYPE_CHECKING

from driftwatt.clock import LONDON, cutoff
from driftwatt.development import MANIFEST, TEST_END, TEST_START

if TYPE_CHECKING:
    from driftwatt.backtest import Result

type Scalar = str | int | float | None


def metrics(pairs: Sequence[tuple[float, float]]) -> dict[str, float | int | None]:
    """Input pairs are (actual MW, forecast MW). Positive bias means overprediction."""
    if not pairs:
        return {"n": 0, "mae": None, "rmse": None, "mape_pct": None, "bias": None}
    errors = [forecast - actual for actual, forecast in pairs]
    return {
        "n": len(pairs),
        "mae": fmean(map(abs, errors)),
        "rmse": sqrt(fmean(e * e for e in errors)),
        "mape_pct": 100 * fmean(abs(f - a) / a for a, f in pairs),
        "bias": fmean(errors),
    }


def compare(rows: Sequence[Result]) -> dict[str, dict[str, float | int | None]]:
    return {
        "weekly_all": metrics([(r.actual_mw, r.prediction_mw) for r in rows]),
        "weekly_matched": metrics(
            [(r.actual_mw, r.prediction_mw) for r in rows if r.ndf_mw is not None]
        ),
        "ndf_matched": metrics([(r.actual_mw, r.ndf_mw) for r in rows if r.ndf_mw is not None]),
    }


def groups(rows: Sequence[Result]) -> dict[str, list[Result]]:
    result: dict[str, list[Result]] = defaultdict(list)
    for r in rows:
        local = r.features.valid_time.astimezone(LONDON)
        season = ("winter", "spring", "summer", "autumn")[(local.month % 12) // 3]
        for name in ("all", f"season/{season}", f"hour/{local.hour:02}", f"day/{local.date()}"):
            result[name].append(r)
    return result


def audit(r: Result) -> dict[str, Scalar]:
    f = r.features
    record: dict[str, Scalar] = {
        "date": str(f.target),
        "period": f.period,
        "valid_utc": f.valid_time.isoformat(),
        "cutoff_utc": cutoff(f.target).isoformat(),
        "training_rows": r.training_size,
        "actual_mw": r.actual_mw,
        "weekly_mw": r.prediction_mw,
        "ndf_mw": r.ndf_mw,
        "ndf_available_at": r.ndf_available_at.isoformat() if r.ndf_available_at else None,
        **f.calendar,
    }
    for name in ("lag_2d_mw", "lag_7d_mw", "holiday_ew", "holiday_scotland", "temperature_c"):
        item = f.inputs.get(name)
        record[name] = item.value if item else None
        record[name + "_valid_time"] = item.valid_time.isoformat() if item else None
        record[name + "_available_at"] = item.available_at.isoformat() if item else None
    return record


def write_report(rows: list[Result], folder: Path = Path("data/processed/phase2")) -> None:
    if not rows:
        raise ValueError("No periods to score")
    folder.mkdir(parents=True, exist_ok=True)
    scores = {name: compare(group) for name, group in groups(rows).items()}
    weather = sum("temperature_c" in r.features.inputs for r in rows)
    summary = {
        "manifest_sha256": sha256(MANIFEST.read_bytes()).hexdigest(),
        "reserved_test": [str(TEST_START), str(TEST_END)],
        "target_days": len({r.features.target for r in rows}),
        "ndf_coverage_pct": 100 * sum(r.ndf_mw is not None for r in rows) / len(rows),
        "lag_adjustments": {
            key: sum(r.features.calendar[key] for r in rows)
            for key in ("lag_2d_adjusted", "lag_7d_adjusted")
        },
        "eligible_weather_periods": weather,
        "scores": scores,
    }
    (folder / "metrics.json").write_text(
        json.dumps(summary, indent=2, allow_nan=False), encoding="utf8"
    )
    with (folder / "periods.csv").open("w", encoding="utf8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(audit(rows[0])))
        writer.writeheader()
        writer.writerows(audit(r) for r in rows)
    print(json.dumps(scores["all"], indent=2))
    print(f"Weather eligible: {weather}/{len(rows)}. Reports: {folder}")
    print("Contains BMRS data © Elexon Limited copyright and database right 2025.")
    print("Weather data by Open-Meteo.com https://open-meteo.com/ (population weighted)")
