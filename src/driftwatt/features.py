"""Point-in-time feature construction shared by backtests and operational forecasts."""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from functools import lru_cache
from math import isfinite

from driftwatt.clock import DAY, HALF, LONDON, cutoff, midnight, periods
from driftwatt.validation import Reading

# GOV.UK frontend a1f643d, public merge of PR 4465.
CALENDAR_RELEASE = datetime(2024, 11, 28, 14, 15, 41, tzinfo=UTC)
SCOTLAND_ANNOUNCEMENT = datetime(2026, 2, 5, 10, 45, tzinfo=UTC)
SCHEDULE = {
    2025: {
        "england-and-wales": {
            "01-01",
            "04-18",
            "04-21",
            "05-05",
            "05-26",
            "08-25",
            "12-25",
            "12-26",
        },
        "scotland": {
            "01-01",
            "01-02",
            "04-18",
            "05-05",
            "05-26",
            "08-04",
            "12-01",
            "12-25",
            "12-26",
        },
    },
    2026: {
        "england-and-wales": {
            "01-01",
            "04-03",
            "04-06",
            "05-04",
            "05-25",
            "08-31",
            "12-25",
            "12-28",
        },
        "scotland": {
            "01-01",
            "01-02",
            "04-03",
            "05-04",
            "05-25",
            "08-03",
            "11-30",
            "12-25",
            "12-28",
        },
    },
}


class History:
    """An index of revisions. Labels and NDF are never exposed to predictors."""

    def __init__(self, readings: Iterable[Reading]) -> None:
        self._rows: dict[tuple[str, datetime], list[Reading]] = defaultdict(list)
        for r in readings:
            if any(t.tzinfo is None for t in (r.valid_time, r.available_at, r.ingested_at)):
                raise ValueError("Timezone required")
            if not isfinite(r.value) or r.available_at > r.ingested_at:
                raise ValueError("Invalid value or availability timestamp")
            if r.series in ("INDO", "NDF") and r.value <= 0:
                raise ValueError("Demand must be positive")
            if r.series == "INDO" and r.available_at < r.valid_time + HALF:
                raise ValueError("Premature INDO")
            self._rows[r.series, r.valid_time.astimezone(UTC)].append(r)

    def select(
        self, series: str, valid: datetime, as_of: datetime, *, live: bool = False
    ) -> Reading | None:
        candidates = [
            r
            for r in self._rows.get((series, valid), ())
            if r.available_at <= as_of and (not live or r.ingested_at <= as_of)
        ]
        if not candidates:
            return None
        best = max(candidates, key=lambda r: r.available_at)
        if any(r.available_at == best.available_at and r.value != best.value for r in candidates):
            raise ValueError(f"Conflicting {series} revisions at {valid}")
        return best


@lru_cache(maxsize=128)
def wall_grid(day: date) -> dict[tuple[int, int, int], datetime]:
    result = {}
    for instant in periods(day):
        local = instant.astimezone(LONDON)
        result[local.hour, local.minute, local.fold] = instant
    return result


def lag_time(valid: datetime, days: int) -> tuple[datetime, bool]:
    """Match local clock and fold. Move only a nonexistent spring hour forward."""
    local = valid.astimezone(LONDON)
    grid = wall_grid(local.date() - days * DAY)
    key = (local.hour, local.minute, local.fold)
    if key in grid:
        # An ordinary target matched to the first of two source hours is also ambiguous.
        return grid[key], (local.hour, local.minute, 1) in grid
    if local.fold:
        return grid[local.hour, local.minute, 0], True
    return grid[local.hour + 1, local.minute, 0], True


@dataclass(frozen=True)
class ScheduledFlag:
    """Published historical schedule, independent of local API receipt."""

    series: str
    valid_time: datetime
    value: float
    available_at: datetime = CALENDAR_RELEASE


@dataclass(frozen=True)
class FeatureRow:
    valid_time: datetime
    period: int
    inputs: dict[str, Reading | ScheduledFlag]
    calendar: dict[str, int]

    @property
    def target(self) -> date:
        return self.valid_time.astimezone(LONDON).date()

    def values(self, *, require_weather: bool = True) -> dict[str, int | float]:
        """The only model-facing columns. Fail closed for incomplete features."""
        required = {"lag_2d_mw", "lag_7d_mw", "holiday_ew", "holiday_scotland"}
        if require_weather:
            required.add("temperature_c")
        if missing := required - self.inputs.keys():
            raise ValueError(f"Unavailable at cutoff: {sorted(missing)}")
        check(self)
        return {**self.calendar, **{name: self.inputs[name].value for name in sorted(required)}}


def check(row: FeatureRow, *, live: bool = False) -> None:
    """Independently verify each feature's identity, delivery time and availability."""
    limit = cutoff(row.target)
    expected = {
        "lag_2d_mw": ("INDO", lag_time(row.valid_time, 2)[0]),
        "lag_7d_mw": ("INDO", lag_time(row.valid_time, 7)[0]),
        "temperature_c": ("weighted", row.valid_time.replace(minute=0)),
        "holiday_ew": ("england-and-wales", midnight(row.target)),
        "holiday_scotland": ("scotland", midnight(row.target)),
    }
    for name, r in row.inputs.items():
        if expected.get(name) != (r.series, r.valid_time):
            raise ValueError(f"Wrong series or source interval for {name}")
        if r.available_at > limit:
            raise ValueError(f"Late input {name}")
        if isinstance(r, ScheduledFlag):
            if live or not name.startswith("holiday") or row.target.year not in SCHEDULE:
                raise ValueError("Wrong calendar vintage")
        else:
            if live and r.ingested_at > limit:
                raise ValueError(f"Late receipt of {name}")
            if name == "temperature_c" and (
                r.nominal_at != r.valid_time - 2 * DAY or r.ingested_at > limit
            ):
                raise ValueError("Unverified previous_day2 weather")
        if name.startswith("holiday") and r.value not in (0, 1):
            raise ValueError("Invalid holiday flag")


def build(history: History, target: date, *, live: bool = False) -> list[FeatureRow]:
    """Create inputs without requesting any target labels or benchmark values."""
    limit = cutoff(target)
    flags: dict[str, Reading | ScheduledFlag] = {}
    for region, name in (("england-and-wales", "holiday_ew"), ("scotland", "holiday_scotland")):
        flag = history.select(region, midnight(target), limit, live=live)
        if flag is None and not live and target.year in SCHEDULE and limit >= CALENDAR_RELEASE:
            value = float(target.strftime("%m-%d") in SCHEDULE[target.year][region])
            release = CALENDAR_RELEASE
            if (
                region == "scotland"
                and target == date(2026, 6, 15)
                and limit >= SCOTLAND_ANNOUNCEMENT
            ):
                value, release = 1.0, SCOTLAND_ANNOUNCEMENT
            flags[name] = ScheduledFlag(region, midnight(target), value, release)
        elif flag is not None:
            flags[name] = flag

    result = []
    for valid, period in periods(target).items():
        local = valid.astimezone(LONDON)
        calendar = {
            "hour": local.hour,
            "minute": local.minute,
            "weekday": target.weekday(),
            "weekend": int(target.weekday() >= 5),
            "month": target.month,
            "day_of_year": target.timetuple().tm_yday,
            "fold": local.fold,
            "bst": int(bool(local.dst())),
        }
        inputs = dict(flags)
        for days in (2, 7):
            stamp, adjusted = lag_time(valid, days)
            obs = history.select("INDO", stamp, limit, live=live)
            if obs is None:
                raise ValueError(f"Missing eligible {days}-day lag at {stamp} for {target}")
            inputs[f"lag_{days}d_mw"] = obs
            calendar[f"lag_{days}d_adjusted"] = int(adjusted)
        # Both half hours use the forecast for the beginning of the UTC hour.
        weather = history.select("weighted", valid.replace(minute=0), limit, live=True)
        if weather is not None:
            inputs["temperature_c"] = weather
        row = FeatureRow(valid, period, inputs, calendar)
        check(row, live=live)
        result.append(row)
    return result
