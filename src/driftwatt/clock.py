"""Settlement periods count elapsed half hours between local midnights."""

from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

LONDON = ZoneInfo("Europe/London")
DAY = timedelta(days=1)
HALF = timedelta(minutes=30)


def midnight(day: date) -> datetime:
    return datetime.combine(day, time.min, LONDON).astimezone(UTC)


def cutoff(target: date) -> datetime:
    return datetime.combine(target - DAY, time(9), LONDON).astimezone(UTC)


def periods(day: date) -> dict[datetime, int]:
    start = midnight(day)
    count = (midnight(day + DAY) - start) // HALF
    return {start + i * HALF: i + 1 for i in range(count)}


def utc(value: str) -> datetime:
    timestamp = datetime.fromisoformat(value)
    if timestamp.tzinfo is None:
        raise ValueError(f"Missing timezone in {value}")
    return timestamp.astimezone(UTC)
