from datetime import UTC, date, datetime, timedelta
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError

import pytest

from driftwatt import sources
from driftwatt.clock import cutoff, periods
from driftwatt.snapshots import load, save
from driftwatt.sources import CITIES, TEMP, Response
from driftwatt.validation import holidays, temperatures

TARGET = date(2025, 3, 30)


def samples(day):
    stamps = [stamp.strftime("%Y-%m-%dT%H:%M") for stamp in periods(day) if not stamp.minute]
    return {
        city: Response(
            "url",
            cutoff(day) + timedelta(minutes=i),
            {
                "utc_offset_seconds": 0,
                "hourly_units": {TEMP: "°C"},
                "hourly": {"time": stamps.copy(), TEMP: [float(i)] * len(stamps)},
            },
        )
        for i, city in enumerate(CITIES)
    }


@pytest.mark.parametrize("day,n", [(TARGET, 23), (date(2025, 10, 26), 25), (date(2025, 6, 7), 24)])
def test_weighted_weather(day, n):
    rows = temperatures(day, samples(day))
    weighted = [r for r in rows if r.series == "weighted"]
    assert len(rows) == n * (1 + len(CITIES))
    assert len(weighted) == n
    expected = (1144900 + 2 * 812000 + 3 * 620700 + 4 * 551900 + 5 * 362300) / 12291600
    assert weighted[0].value == pytest.approx(expected)
    assert weighted[0].available_at == cutoff(day) + timedelta(minutes=5)
    assert weighted[0].nominal_at == weighted[0].valid_time - timedelta(hours=48)
    assert weighted[0].nominal_at < cutoff(day) < weighted[0].available_at


def test_no_substitution_for_missing_weather():
    inputs = samples(TARGET)
    data = inputs["Glasgow"].body["hourly"]
    data[TEMP][0] = None
    with pytest.raises(ValueError):
        temperatures(TARGET, inputs)
    data[TEMP][0] = 2
    data["time"][0] = data["time"][1]
    with pytest.raises(ValueError, match="grid"):
        temperatures(TARGET, inputs)
    data["temperature_2m"] = data.pop(TEMP)
    with pytest.raises(KeyError):
        temperatures(TARGET, inputs)


def test_regional_holiday_coverage():
    source = Response(
        "url",
        datetime.now(UTC),
        {
            region: {"division": region, "events": [{"date": day}]}
            for region, day in [("scotland", "2025-01-02"), ("england-and-wales", "2025-01-01")]
        },
    )
    rows = holidays(date(2025, 1, 2), source)
    assert [r.value for r in rows] == [0, 1]
    with pytest.raises(ValueError, match="coverage"):
        holidays(date(2020, 1, 1), source)


def test_snapshot_integrity(tmp_path):
    inputs = samples(TARGET)
    path = save(TARGET, "inputs", inputs, tmp_path)
    assert path == save(TARGET, "inputs", inputs, tmp_path)
    assert load(path) == (TARGET, "inputs", inputs)
    path.write_bytes(b"{}")
    with pytest.raises(ValueError, match="checksum"):
        load(path)


def test_queries():
    with patch.object(sources, "get") as get:
        sources.collect(TARGET, "all")
        calls = get.call_args_list
        assert calls[0].kwargs["settlementDateFrom"] == "2025-03-30"
        assert calls[1].args[0].endswith("/history")
        assert calls[1].kwargs["publishTime"] == cutoff(TARGET).isoformat()
        assert calls[2].kwargs["publishDateTimeTo"] == cutoff(TARGET).isoformat()
        assert len(calls[4:]) == len(CITIES)
        assert all(c.kwargs["hourly"] == "temperature_2m_previous_day2" for c in calls[4:])
        sources.weather("London", date(2025, 10, 26))
        assert get.call_args.kwargs["start_date"] == "2025-10-25"
        sources.day_ahead()
        assert get.call_args.args[0].endswith("/day-ahead")
        assert "publishTime" not in get.call_args.kwargs


def test_transport_retries_only_transient_errors():
    response = MagicMock()
    response.__enter__.return_value.read.return_value = b'{"data":[]}'
    with patch.object(sources, "urlopen") as request, patch.object(sources.time, "sleep") as sleep:
        request.side_effect = [HTTPError("url", 429, "busy", {"Retry-After": "2"}, None), response]
        assert sources.get("https://example.org").body == {"data": []}
        sleep.assert_called_once_with(2)
        request.side_effect = HTTPError("url", 400, "invalid", {}, None)
        with pytest.raises(HTTPError):
            sources.get("https://example.org")
        assert request.call_count == 3
