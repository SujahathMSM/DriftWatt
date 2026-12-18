"""Turn provider responses into checked, timezone-aware observations."""

import math
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pandas as pd
import pandera.pandas as pa

from driftwatt.clock import DAY, HALF, cutoff, midnight, periods, utc
from driftwatt.sources import CITIES, TEMP, Response

MW = pa.DataFrameSchema(
    {
        "period": pa.Column(int, pa.Check.in_range(1, 50), unique=True),
        "value": pa.Column(float, pa.Check.gt(0)),
        "valid_time": pa.Column(pd.DatetimeTZDtype(tz="UTC"), unique=True),
        "available_at": pa.Column(pd.DatetimeTZDtype(tz="UTC")),
    }
)


@dataclass(frozen=True)
class Reading:
    series: str
    valid_time: datetime
    value: float
    available_at: datetime
    ingested_at: datetime
    period: int | None = None
    nominal_at: datetime | None = None


def number(value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        raise ValueError(f"Missing or invalid numeric value {value!r}")
    return float(value)


def demand(target: date, sources: dict[str, Response], actual: bool) -> list[Reading]:
    grid = periods(target)
    chosen: dict[datetime, Reading] = {}
    seen: dict[tuple[datetime, datetime], float] = {}
    for name in ("outturn",) if actual else ("history", "archive"):
        source = sources[name]
        for row in source.body["data"]:
            if not actual:
                if name == "archive" and row["dataset"] != "NDF":
                    raise ValueError("Unexpected archive series")
                if row["boundary"] != "N" or date.fromisoformat(row["settlementDate"]) != target:
                    continue
            start = utc(row["startTime"])
            issued = utc(row["publishTime"])
            period = row["settlementPeriod"]
            if (
                date.fromisoformat(row["settlementDate"]) != target
                or type(period) is not int
                or start not in grid
                or grid[start] != period
            ):
                raise ValueError(f"Settlement date or period mismatch at {start}")
            if actual:
                if start in chosen or issued < start + HALF:
                    raise ValueError(f"Duplicate or premature outturn at {start}")
                value = number(row["initialDemandOutturn"])
            else:
                raw = row["demand" if name == "archive" else "nationalDemand"]
                if issued > cutoff(target) or raw is None:
                    continue
                value = number(raw)
                if seen.setdefault((start, issued), value) != value:
                    raise ValueError(f"Conflicting NDF revision at {start}")
                if start in chosen and issued <= chosen[start].available_at:
                    continue
            chosen[start] = Reading(
                "INDO" if actual else "NDF", start, value, issued, source.ingested_at, period
            )
    if actual and chosen.keys() != grid.keys():
        raise ValueError(f"Incomplete INDO day: {len(chosen)}/{len(grid)} periods")
    rows = sorted(chosen.values(), key=lambda item: item.valid_time)
    if rows:
        MW.validate(pd.DataFrame([asdict(item) for item in rows]))
    return rows


def temperatures(target: date, sources: dict[str, Response]) -> list[Reading]:
    hours = {start for start in periods(target) if start.minute == 0}
    by_hour: dict[datetime, list[Reading]] = {hour: [] for hour in hours}
    result = []
    for city in CITIES:
        source = sources[city]
        body = source.body
        if body["utc_offset_seconds"] != 0 or body["hourly_units"][TEMP] != "°C":
            raise ValueError(f"Unexpected timezone or unit for {city}")
        data = body["hourly"]
        seen = set()
        for stamp, value in zip(data["time"], data[TEMP], strict=True):
            parsed = datetime.fromisoformat(stamp)
            if parsed.tzinfo is not None:
                raise ValueError("Expected timezone-free GMT fields")
            valid = parsed.replace(tzinfo=UTC)
            if not midnight(target) <= valid < midnight(target + DAY):
                continue
            if valid in seen or valid not in hours:
                raise ValueError(f"Invalid hourly grid for {city}")
            seen.add(valid)
            # A lead time alone cannot prove historical availability.
            item = Reading(
                city,
                valid,
                number(value),
                source.ingested_at,
                source.ingested_at,
                nominal_at=valid - 2 * DAY,
            )
            by_hour[valid].append(item)
            result.append(item)
        if seen != hours:
            raise ValueError(f"Incomplete weather for {city}")
    population = sum(city[2] for city in CITIES.values())
    for hour, rows in sorted(by_hour.items()):
        value = sum(r.value * CITIES[r.series][2] for r in rows) / population
        observed = max(r.ingested_at for r in rows)
        result.append(
            Reading(
                "weighted", hour, value, observed, observed, nominal_at=hour - timedelta(hours=48)
            )
        )
    return result


def holidays(target: date, source: Response) -> list[Reading]:
    result = []
    for region in ("england-and-wales", "scotland"):
        division = source.body[region]
        dates = [date.fromisoformat(event["date"]) for event in division["events"]]
        if division["division"] != region or target.year not in {day.year for day in dates}:
            raise ValueError(f"Bank holiday coverage unavailable for {region}, {target.year}")
        result.append(
            Reading(
                region,
                midnight(target),
                float(target in dates),
                source.ingested_at,
                source.ingested_at,
            )
        )
    return result


def validate(target: date, mode: str, sources: dict[str, Response]) -> list[Reading]:
    if mode not in {"all", "actual", "inputs"}:
        raise ValueError("Unknown mode")
    rows = []
    if mode != "inputs":
        rows.extend(demand(target, sources, actual=True))
    if mode != "actual":
        rows.extend(demand(target, sources, actual=False))
        rows.extend(temperatures(target, sources))
        rows.extend(holidays(target, sources["holidays"]))
    for row in rows:
        if row.ingested_at.tzinfo is None or row.available_at > row.ingested_at:
            raise ValueError(f"Impossible publication or retrieval time for {row.series}")
    return rows
