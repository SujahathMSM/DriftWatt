from dataclasses import replace
from datetime import date, timedelta

import pytest

from driftwatt.clock import DAY, HALF, LONDON, cutoff, midnight, periods, utc
from driftwatt.features import CALENDAR_RELEASE, History, build, check, lag_time
from driftwatt.validation import Reading

TARGET = date(2025, 7, 14)


def observations(target=TARGET):
    return [
        Reading("INDO", stamp, days * 1000 + i, stamp + HALF, stamp + HALF, i)
        for days in (7, 2)
        for stamp, i in periods(target - days * DAY).items()
    ]


def weather(target=TARGET):
    at = cutoff(target)
    return [
        Reading("weighted", stamp, 10 + stamp.hour, at, at, nominal_at=stamp - 2 * DAY)
        for stamp in periods(target)
        if not stamp.minute
    ]


def test_forecast_without_labels_and_exact_calendar_lags():
    row = build(History(observations()), TARGET)[0]
    values = row.values(require_weather=False)
    assert values["lag_2d_mw"] == 2001 and values["lag_7d_mw"] == 7001
    assert row.valid_time == utc("2025-07-13T23:00:00Z")
    assert values["weekday"] == 0 and values["hour"] == 0 and values["bst"] == 1
    assert not {"INDO", "NDF", "actual_mw", "ndf_mw"} & values.keys()
    assert all(source.available_at <= cutoff(TARGET) for source in row.inputs.values())


@pytest.mark.parametrize("day,n", [(date(2025, 3, 30), 46), (date(2025, 10, 26), 50), (TARGET, 48)])
def test_weather_matches_each_utc_half_hour(day, n):
    features = build(History(observations(day) + weather(day)), day)
    assert len(features) == n
    for row in features:
        assert row.values()["temperature_c"] == 10 + row.valid_time.hour
        assert row.inputs["temperature_c"].available_at == cutoff(day)
    if n == 50:
        assert features[2].calendar["fold"] == 0 and features[4].calendar["fold"] == 1
        assert features[2].inputs["lag_7d_mw"] == features[4].inputs["lag_7d_mw"]
        assert features[2].values()["temperature_c"] != features[4].values()["temperature_c"]


@pytest.mark.parametrize(
    "valid,days,expected,adjusted",
    [
        ("2025-04-06T00:30Z", 7, "2025-03-30T01:30Z", True),
        ("2025-04-01T00:00Z", 2, "2025-03-30T01:00Z", True),
        ("2025-04-06T02:00Z", 7, "2025-03-30T02:00Z", False),
        ("2025-11-02T01:30Z", 7, "2025-10-26T00:30Z", True),
        ("2025-10-26T01:30Z", 7, "2025-10-19T00:30Z", True),
        ("2025-10-26T18:30Z", 7, "2025-10-19T17:30Z", False),
    ],
)
def test_lag_clock_change_policy(valid, days, expected, adjusted):
    assert lag_time(utc(valid), days) == (utc(expected), adjusted)


def test_missing_regular_input_never_uses_clock_fallback():
    with pytest.raises(ValueError, match="Missing eligible 7-day"):
        build(History(observations()[1:]), TARGET)


def test_latest_eligible_revision_and_no_future_dependency():
    original = observations()
    limit = cutoff(TARGET)
    kept = replace(original[0], value=7900, available_at=limit, ingested_at=limit)
    after = limit + timedelta(microseconds=1)
    late = replace(original[0], value=9999, available_at=after, ingested_at=after)
    origin = midnight(TARGET - DAY) + timedelta(hours=12)
    irrelevant = Reading("INDO", origin, 99999, origin + HALF, origin + HALF)
    a = build(History(original + [kept]), TARGET)
    b = build(History([irrelevant, late, kept, *original]), TARGET)
    assert a == b and a[0].inputs["lag_7d_mw"].value == 7900
    with pytest.raises(ValueError, match="Missing eligible"):
        build(History([late, *original[1:]]), TARGET)
    with pytest.raises(ValueError, match="Conflicting"):
        build(History([kept, replace(kept, value=7899), *original]), TARGET)


def test_check_blocks_tampered_feature_timestamp_and_series():
    row = build(History(observations()), TARGET)[0]
    obs = observations()[0]
    for bad in (
        replace(obs, available_at=cutoff(TARGET) + HALF),
        replace(obs, series="NDF"),
        replace(obs, valid_time=obs.valid_time + HALF),
    ):
        with pytest.raises(ValueError):
            check(replace(row, inputs={**row.inputs, "lag_7d_mw": bad}))


def test_archive_weather_and_observations_cannot_become_model_inputs():
    obs = weather()[0]
    later = replace(obs, ingested_at=cutoff(TARGET) + HALF)
    observed = replace(obs, series="temperature_2m", nominal_at=None)
    row = build(History([*observations(), later, observed]), TARGET)[0]
    assert "temperature_c" not in row.inputs
    with pytest.raises(ValueError, match="temperature_c"):
        row.values()
    previous_day1 = replace(obs, nominal_at=obs.valid_time - DAY)
    with pytest.raises(ValueError, match="previous_day2"):
        build(History([*observations(), previous_day1]), TARGET)


def test_live_receipt_required_even_for_published_demand():
    obs = observations()
    obs[0] = replace(obs[0], ingested_at=cutoff(TARGET) + HALF)
    assert build(History(obs), TARGET)
    with pytest.raises(ValueError, match="Missing eligible"):
        build(History(obs), TARGET, live=True)


def test_calendar_is_regional_and_vintage_safe():
    target = date(2025, 8, 4)
    late = midnight(target)
    erroneous = Reading("scotland", late, 0, late, late)
    row = build(History([*observations(target), erroneous]), target)[0]
    assert row.inputs["holiday_scotland"].available_at == CALENDAR_RELEASE
    assert row.inputs["holiday_scotland"].value == 1
    assert row.inputs["holiday_ew"].value == 0
    assert row.valid_time.astimezone(LONDON).date() == target


def test_shared_live_and_replay_feature_values():
    target = date(2027, 6, 3)  # Outside both pinned historical schedules.
    limit = cutoff(target)
    rows = [*observations(target), *weather(target)]
    history = History(rows)
    with pytest.raises(ValueError, match="holiday"):
        build(history, target)[0].values()
    rows.extend(
        Reading(region, midnight(target), 0, limit, limit)
        for region in ("scotland", "england-and-wales")
    )
    history = History(rows)
    assert [r.values() for r in build(history, target, live=True)] == [
        r.values() for r in build(history, target)
    ]
