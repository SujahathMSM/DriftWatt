from datetime import UTC, date, datetime, timedelta

import pytest
from pandera.errors import SchemaError

from driftwatt.clock import HALF, cutoff, periods, utc
from driftwatt.sources import Response
from driftwatt.validation import demand, validate

TARGET = date(2025, 1, 15)
NOW = datetime(2026, 1, 1, tzinfo=UTC)


def actual(day=TARGET):
    return Response(
        "test",
        NOW,
        {
            "data": [
                {
                    "startTime": stamp.isoformat(),
                    "publishTime": (stamp + HALF).isoformat(),
                    "settlementDate": day.isoformat(),
                    "settlementPeriod": i,
                    "initialDemandOutturn": 21000 + i,
                    "initialTransmissionSystemDemandOutturn": 31000,
                }
                for stamp, i in periods(day).items()
            ]
        },
    )


@pytest.mark.parametrize(
    "day,count,cutoff_hour",
    [
        (TARGET, 48, 9),
        (date(2025, 3, 30), 46, 9),
        (date(2025, 10, 26), 50, 8),
        (date(2025, 6, 14), 48, 8),
    ],
)
def test_complete_day(day, count, cutoff_hour):
    rows = validate(day, "actual", {"outturn": actual(day)})
    assert len(rows) == count
    assert rows[0].value == 21001
    assert rows[-1].period == count
    assert cutoff(day).hour == cutoff_hour
    assert all(row.valid_time.tzinfo is UTC for row in rows)
    assert rows[-1].valid_time - rows[0].valid_time == (count - 1) * HALF


def test_repeated_hour_has_two_distinct_periods():
    grid = periods(date(2025, 10, 26))
    assert grid[utc("2025-10-26T01:30:00+01:00")] == 4
    assert grid[utc("2025-10-26T01:30:00+00:00")] == 6


@pytest.mark.parametrize(
    "field,value",
    [
        ("initialDemandOutturn", None),
        ("initialDemandOutturn", float("nan")),
        ("initialDemandOutturn", True),
        ("initialDemandOutturn", -1),
        ("settlementPeriod", 2),
        ("settlementDate", "2025-01-14"),
        ("publishTime", "2025-01-15T00:00:00Z"),
        ("startTime", "2025-01-15T00:00:00"),
    ],
)
def test_corrupt_measurement(field, value):
    source = actual()
    source.body["data"][0][field] = value
    with pytest.raises((ValueError, SchemaError)):
        validate(TARGET, "actual", {"outturn": source})


def test_duplicate_and_incomplete_days():
    source = actual()
    data = source.body["data"]
    data.append(data[0])
    with pytest.raises(ValueError, match="Duplicate"):
        validate(TARGET, "actual", {"outturn": source})
    data.pop()
    data.pop()
    with pytest.raises(ValueError, match="Incomplete"):
        validate(TARGET, "actual", {"outturn": source})


def revision(minutes, value=25000):
    return {
        "settlementDate": TARGET.isoformat(),
        "settlementPeriod": 1,
        "boundary": "N",
        "startTime": "2025-01-15T00:00:00Z",
        "publishTime": (cutoff(TARGET) + timedelta(minutes=minutes)).isoformat(),
        "dataset": "NDF",
        "demand": value,
    }


def ndf(history, archive):
    return demand(
        TARGET,
        {
            "history": Response("url", NOW, {"data": history}),
            "archive": Response("url", NOW, {"data": archive}),
        },
        False,
    )


def test_latest_as_of_each_period_and_missing_coverage():
    history = dict(revision(-15), nationalDemand=24000)
    archive = [revision(1, 99999), revision(0), revision(-30, 23000), revision(-1, None)]
    rows = ndf([history], archive)
    assert len(rows) == 1
    assert rows[0].available_at == cutoff(TARGET)
    assert rows[0].value == 25000
    assert (
        ndf(
            [],
            [
                revision(1),
                dict(revision(0), boundary="zonal"),
                dict(revision(0), settlementDate="2025-01-16"),
            ],
        )
        == []
    )


def test_conflicting_revisions():
    with pytest.raises(ValueError, match="Conflicting"):
        ndf([], [revision(-1), revision(-1, 24000)])
