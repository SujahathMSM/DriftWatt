"""Shared model inputs. Only this fixed projection crosses into the estimators."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from math import cos, sin, tau

import numpy as np
from numpy.typing import NDArray

from driftwatt.clock import DAY, cutoff
from driftwatt.development import TEST_START
from driftwatt.features import FeatureRow, History, build
from driftwatt.training_data import FIRST, dates

type Matrix = NDArray[np.float64]
COLUMNS = (
    "lag_2d_mw",
    "lag_7d_mw",
    "holiday_ew",
    "holiday_scotland",
    "hour_sin",
    "hour_cos",
    "year_sin",
    "year_cos",
    "bst",
    "fold",
    "lag_2d_adjusted",
    "lag_7d_adjusted",
    "mon",
    "tue",
    "wed",
    "thu",
    "fri",
    "sat",
    "sun",
)


def project(row: FeatureRow) -> list[float]:
    v = row.values(require_weather=False)
    hour = tau * (v["hour"] + v["minute"] / 60) / 24
    year = tau * (v["day_of_year"] - 1) / 365.25
    return [
        v["lag_2d_mw"],
        v["lag_7d_mw"],
        v["holiday_ew"],
        v["holiday_scotland"],
        sin(hour),
        cos(hour),
        sin(year),
        cos(year),
        v["bst"],
        v["fold"],
        v["lag_2d_adjusted"],
        v["lag_7d_adjusted"],
        *(float(v["weekday"] == i) for i in range(7)),
    ]


@dataclass(frozen=True)
class Design:
    rows: tuple[FeatureRow, ...]
    x: Matrix

    @classmethod
    def create(cls, history: History, first: date, last: date, *, live: bool = False) -> "Design":
        if first > last:
            raise ValueError("Empty date range")
        rows = tuple(row for day in dates(first, last) for row in build(history, day, live=live))
        return cls(rows, np.asarray([project(row) for row in rows], dtype=np.float64))


def labels(history: History, rows: Sequence[FeatureRow], as_of: datetime) -> Matrix:
    values = []
    for row in rows:
        label = history.select("INDO", row.valid_time, as_of)
        if label is None:
            raise ValueError(f"Missing eligible training/scoring label at {row.valid_time}")
        values.append(label.value)
    return np.asarray(values, dtype=np.float64)


def training(history: History, design: Design, origin: date) -> tuple[Matrix, Matrix]:
    """Earlier examples retain their own feature cutoffs. Purge the incomplete day."""
    if origin > TEST_START or design.rows[-1].target >= TEST_START:
        raise ValueError("Holdout excluded from fitting")
    end = origin - 2 * DAY
    n = sum(row.target <= end for row in design.rows)
    if n == 0 or design.rows[n - 1].target != end:
        raise ValueError("Training history does not reach the purged boundary")
    return design.x[:n], labels(history, design.rows[:n], cutoff(origin))


@dataclass(frozen=True)
class Window:
    origin: date
    train_x: Matrix
    train_y: Matrix
    forecast: Design
    actual: Matrix


def development(history: History) -> Design:
    return Design.create(history, FIRST + 7 * DAY, TEST_START - DAY)


def window(history: History, design: Design, start: date, last: date) -> Window:
    if last >= TEST_START:
        raise ValueError("Validation overlaps test")
    x, y = training(history, design, start)
    future = Design.create(history, start, last)
    return Window(
        start, x, y, future, labels(history, future.rows, datetime.max.replace(tzinfo=UTC))
    )
