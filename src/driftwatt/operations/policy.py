"""Determine operating limits exclusively from out-of-fold development data."""

import json
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from driftwatt.design import Matrix
from driftwatt.train import REPORT, digest

FILE = Path("ops/policy.json")


@dataclass(frozen=True)
class Policy:
    validation_sha256: str
    weekly_mae: float
    model_mae: float
    drift: float
    bias: float
    margin: float
    latency_ms: float
    params: dict[str, float | int]


def distance(reference: Matrix, current: Matrix) -> float:
    """Mean absolute displacement of 101 quantiles in reference standard deviations."""
    if (
        min(len(reference), len(current)) < 1
        or not np.isfinite(reference).all()
        or not np.isfinite(current).all()
    ):
        raise ValueError("Missing or nonfinite data")
    grid = np.linspace(0, 1, 101)
    return float(
        np.abs(np.quantile(current, grid) - np.quantile(reference, grid)).mean()
        / max(float(np.std(reference)), 1.0)
    )


def calibrate() -> Policy:
    path = REPORT / "validation/forecasts.csv"
    frame = pd.read_csv(path)
    times = pd.to_datetime(frame.utc, utc=True).dt.tz_convert("Europe/London")
    if len(frame) != 2688 or times.max().date().isoformat() >= "2026-09-01" or not times.is_unique:
        raise ValueError("Expected Phase 3 development windows")
    errors: dict[str, list[float]] = {"weekly": [], "xgboost": []}
    drift = []
    bias = []
    for _, block in frame.groupby(times.dt.strftime("%Y-%m")):
        if len(block) != 672:
            raise ValueError("Each window needs fourteen complete days")
        half = 336
        for start in range(0, half + 1, 48):
            week = block.iloc[start : start + half]
            for name in errors:
                diff = week[name] - week.actual
                errors[name].append(float(diff.abs().mean()))
                if name == "xgboost":
                    bias.append(abs(float(diff.mean())))
        # Weekly lag is the same feature as the live forecasting job.
        drift.append(distance(block.weekly.to_numpy()[:half], block.weekly.to_numpy()[half:]))

    def p95(x: list[float]) -> float:
        return float(np.quantile(x, 0.95))

    # Require at least a quarter of the development uplift or one percent.
    gain = 1 - float(
        (frame.xgboost - frame.actual).abs().mean() / (frame.weekly - frame.actual).abs().mean()
    )
    trials = json.loads((REPORT / "trials.json").read_bytes())["xgboost"]
    return Policy(
        digest(path),
        p95(errors["weekly"]),
        p95(errors["xgboost"]),
        p95(drift),
        p95(bias),
        max(0.01, gain / 4),
        1000.0,
        min(trials, key=lambda t: t["mae"])["params"],
    )


def policy() -> Policy:
    return Policy(**json.loads(FILE.read_bytes()))


def gate(
    p: Policy,
    truth: Matrix,
    champion: Matrix,
    candidate: Matrix,
    latency_ms: float,
    *,
    clean: bool,
    independent: bool,
    stress_ok: bool,
) -> list[str]:
    if (
        not clean
        or not independent
        or truth.shape != champion.shape
        or truth.shape != candidate.shape
        or truth.ndim != 1
        or not len(truth)
        or any(not np.isfinite(v).all() or np.min(v) <= 0 for v in (truth, champion, candidate))
    ):
        return ["invalid data or overlap"]
    reasons = []
    live = float(np.abs(champion - truth).mean())
    loss = float(np.abs(candidate - truth).mean())
    if live == 0 or loss > live * (1 - p.margin):
        reasons.append("insufficient MAE improvement")
    if abs(float((candidate - truth).mean())) > p.bias:
        reasons.append("bias")
    if not 0 <= latency_ms <= p.latency_ms:
        reasons.append("latency")
    if not stress_ok:
        reasons.append("clock-change stress")
    return reasons


if __name__ == "__main__":
    FILE.write_text(json.dumps(asdict(calibrate()), indent=2) + "\n", encoding="utf8")
