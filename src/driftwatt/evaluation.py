"""Compare every model on all intervals and on the common NDF subset."""

import csv
import json
from collections import defaultdict
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from driftwatt.clock import LONDON, cutoff
from driftwatt.design import Matrix, labels
from driftwatt.features import FeatureRow, History
from driftwatt.models import NAMES
from driftwatt.reporting import metrics

type Scores = dict[str, dict[str, float]]


def report(
    folder: Path, history: History, rows: Sequence[FeatureRow], predictions: dict[str, Matrix]
) -> Scores:
    if set(predictions) != set(NAMES) or any(len(x) != len(rows) for x in predictions.values()):
        raise ValueError("Missing prediction")
    folder.mkdir(parents=True, exist_ok=True)
    actual = labels(history, rows, datetime.max.replace(tzinfo=UTC))
    groups: dict[str, list[int]] = defaultdict(list)
    forecasts: dict[str, list[float]] = {
        name: list(map(float, x)) for name, x in predictions.items()
    }
    forecasts["weekly"] = [r.inputs["lag_7d_mw"].value for r in rows]
    benchmarks = {}
    with (folder / "forecasts.csv").open("w", newline="", encoding="utf8") as f:
        out = csv.writer(f)
        out.writerow(["utc", "cutoff", "actual", *forecasts, "ndf", "ndf_published"])
        for i, row in enumerate(rows):
            instant = row.valid_time
            limit = cutoff(row.target)
            ndf = history.select("NDF", instant, limit)
            if ndf:
                benchmarks[i] = ndf.value
            out.writerow(
                [
                    instant.isoformat(),
                    limit.isoformat(),
                    actual[i],
                    *(v[i] for v in forecasts.values()),
                    ndf.value if ndf else "",
                    ndf.available_at.isoformat() if ndf else "",
                ]
            )
            local = instant.astimezone(LONDON)
            season = ("winter", "spring", "summer", "autumn")[(local.month % 12) // 3]
            for key in (
                "overall",
                f"season/{season}",
                f"hour/{local.hour:02}",
                f"month/{row.target:%Y-%m}",
            ):
                groups[key].append(i)
    summary = {}
    for key, indices in groups.items():
        matched = [i for i in indices if i in benchmarks]
        full = {
            name: metrics([(float(actual[i]), v[i]) for i in indices])
            for name, v in forecasts.items()
        }
        paired = {
            name: metrics([(float(actual[i]), v[i]) for i in matched])
            for name, v in forecasts.items()
        }
        paired["ndf"] = metrics([(float(actual[i]), benchmarks[i]) for i in matched])
        summary[key] = {"all": full, "matched": paired}
    (folder / "metrics.json").write_text(
        json.dumps(summary, indent=2, allow_nan=False), encoding="utf8"
    )
    print(json.dumps(summary["overall"], indent=2))
    return {
        name: {k: float(v) for k, v in score.items() if v is not None}
        for name, score in summary["overall"]["all"].items()
    }
