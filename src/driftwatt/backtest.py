"""Daily rolling origins and the seasonal naive benchmark."""

from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from math import isfinite

from driftwatt.clock import DAY, cutoff
from driftwatt.development import TARGETS, dataset, required
from driftwatt.features import FeatureRow, History, build


@dataclass(frozen=True)
class Example:
    features: FeatureRow
    label_mw: float
    label_available_at: datetime


@dataclass(frozen=True)
class Fold:
    target: date
    training: tuple[Example, ...]
    forecast: tuple[FeatureRow, ...]


@dataclass(frozen=True)
class Result:
    features: FeatureRow
    actual_mw: float
    prediction_mw: float
    ndf_mw: float | None
    ndf_available_at: datetime | None
    training_size: int


def folds(history: History, dates: tuple[date, ...], *, warmup: int = 0) -> Iterator[Fold]:
    """Expand across supplied dates. Never train on the partly observed origin day."""
    required(dates)
    if not 0 <= warmup < len(dates):
        raise ValueError("Invalid warmup count")
    prior: list[FeatureRow] = []
    for index, target in enumerate(dates):
        current = tuple(build(history, target))
        if index >= warmup:
            training = []
            for row in prior:
                if row.target > target - 2 * DAY:
                    continue
                label = history.select("INDO", row.valid_time, cutoff(target))
                if label is not None:
                    training.append(Example(row, label.value, label.available_at))
            yield Fold(target, tuple(training), current)
        prior.extend(current)


def weekly(fold: Fold) -> list[float]:
    """Last week's matching London half hour. No fitted parameters."""
    return [r.inputs["lag_7d_mw"].value for r in fold.forecast]


def evaluate(
    history: History,
    dates: tuple[date, ...],
    predict: Callable[[Fold], Sequence[float]] = weekly,
    *,
    warmup: int = 0,
) -> list[Result]:
    results = []
    for fold in folds(history, dates, warmup=warmup):
        # The predictor cannot see the scoring labels or the external benchmark.
        estimates = tuple(predict(fold))
        for row, estimate in zip(fold.forecast, estimates, strict=True):
            if not isfinite(estimate):
                raise ValueError("Non-finite prediction")
            actual = history.select("INDO", row.valid_time, datetime.max.replace(tzinfo=UTC))
            if actual is None:
                raise ValueError(f"Missing scoring label for {row.valid_time}")
            ndf = history.select("NDF", row.valid_time, cutoff(fold.target))
            results.append(
                Result(
                    row,
                    actual.value,
                    estimate,
                    ndf.value if ndf else None,
                    ndf.available_at if ndf else None,
                    len(fold.training),
                )
            )
    return results


def main() -> None:
    from driftwatt.reporting import write_report

    results = evaluate(History(dataset()), TARGETS)
    write_report(results)


if __name__ == "__main__":
    main()
