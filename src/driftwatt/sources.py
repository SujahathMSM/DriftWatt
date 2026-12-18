"""Public, keyless HTTP clients. One settlement day per request group."""

import json
import time
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from driftwatt.clock import DAY, cutoff, midnight

ELEXON = "https://data.elexon.co.uk/bmrs/api/v1"
WEATHER = "https://previous-runs-api.open-meteo.com/v1/forecast"
HOLIDAYS = "https://www.gov.uk/bank-holidays.json"
TEMP = "temperature_2m_previous_day2"

# Approximate city-centre coordinates and census counts. See docs/data.md.
CITIES = {
    "London": (51.507, -0.128, 8799800),
    "Birmingham": (52.48, -1.90, 1144900),
    "Leeds": (53.80, -1.55, 812000),
    "Glasgow": (55.86, -4.25, 620700),
    "Manchester": (53.48, -2.24, 551900),
    "Cardiff": (51.48, -3.18, 362300),
}


@dataclass(frozen=True)
class Response:
    url: str
    ingested_at: datetime
    body: dict[str, Any]


def get(url: str, **params: str) -> Response:
    if params:
        url += "?" + urlencode(params)
    request = Request(url, headers={"Accept": "application/json", "User-Agent": "DriftWatt/0.1"})
    for attempt in range(3):
        try:
            with urlopen(request, timeout=30) as stream:
                body = json.load(stream)
            if not isinstance(body, dict) or body.get("error"):
                raise ValueError(f"Unexpected response from {url}")
            return Response(url, datetime.now(UTC), body)
        except HTTPError as exc:
            if exc.code not in {429, 500, 502, 503, 504} or attempt == 2:
                raise
            delay = exc.headers.get("Retry-After")
            if delay and (not delay.isdecimal() or int(delay) > 60):
                raise
            time.sleep(int(delay) if delay else 2**attempt)
        except (URLError, TimeoutError):
            if attempt == 2:
                raise
            time.sleep(2**attempt)
    raise AssertionError("Retry loop exhausted")


def outturn(target: date) -> Response:
    day = target.isoformat()
    return get(
        f"{ELEXON}/demand/outturn", settlementDateFrom=day, settlementDateTo=day, format="json"
    )


def day_ahead(at: datetime | None = None) -> Response:
    url = f"{ELEXON}/forecast/demand/day-ahead"
    if at is None:
        return get(url, format="json")
    if at.tzinfo is None:
        raise ValueError("An aware publication cutoff is required")
    return get(url + "/history", publishTime=at.astimezone(UTC).isoformat(), format="json")


def archive(target: date) -> Response:
    end = cutoff(target)
    return get(
        f"{ELEXON}/datasets/NDF",
        publishDateTimeFrom=(end - DAY).isoformat(),
        publishDateTimeTo=end.isoformat(),
        format="json",
    )


def weather(city: str, target: date, through: date | None = None) -> Response:
    lat, lon, _ = CITIES[city]
    start = midnight(target).date()
    end = (midnight((through or target) + DAY) - datetime.resolution).date()
    return get(
        WEATHER,
        latitude=str(lat),
        longitude=str(lon),
        hourly=TEMP,
        start_date=start.isoformat(),
        end_date=end.isoformat(),
        timezone="GMT",
    )


def collect(target: date, mode: str) -> dict[str, Response]:
    result = {}
    if mode in {"actual", "all"}:
        result["outturn"] = outturn(target)
    if mode in {"inputs", "all"}:
        result["history"] = day_ahead(cutoff(target))
        result["archive"] = archive(target)
        result["holidays"] = get(HOLIDAYS)
        for city in CITIES:
            result[city] = weather(city, target)
    if not result:
        raise ValueError("Unknown collection mode")
    return result
