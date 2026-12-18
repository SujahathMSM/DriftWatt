from dataclasses import replace
from datetime import date

import pytest

from driftwatt.backtest import evaluate, folds, weekly
from driftwatt.clock import DAY, HALF, cutoff, midnight, periods
from driftwatt.development import TEST_START, dataset, required
from driftwatt.features import History
from driftwatt.reporting import audit, compare, groups, metrics
from driftwatt.validation import Reading

DAYS = tuple(date(2025, 3, 29) + i * DAY for i in range(4))


def sample():
    return [
        Reading("INDO", stamp, 10000 + day.day * 100 + i, stamp + HALF, stamp + HALF, i)
        for day in required(DAYS)
        for stamp, i in periods(day).items()
    ]


def test_expanding_origins_exclude_incomplete_day_and_preserve_cutoffs():
    runs = list(folds(History(sample()), DAYS))
    assert [len(f.forecast) for f in runs] == [48, 46, 48, 48]
    assert [len(f.training) for f in runs] == [0, 0, 48, 94]
    for fold in runs:
        for ex in fold.training:
            assert ex.features.target <= fold.target - 2 * DAY
            assert ex.label_available_at <= cutoff(fold.target)
            assert all(
                r.available_at <= cutoff(ex.features.target) for r in ex.features.inputs.values()
            )
    assert len(list(folds(History(sample()), DAYS, warmup=2))) == 2


def test_late_correction_changes_score_but_never_rewrites_earlier_training():
    raw = sample()
    original = next(r for r in raw if r.valid_time == midnight(DAYS[0]))
    late = cutoff(DAYS[-1]) + HALF
    corrected = replace(original, available_at=late, ingested_at=late, value=99999)
    before = History(raw)
    after = History([*raw, corrected])
    assert list(folds(before, DAYS)) == list(folds(after, DAYS))
    scored = evaluate(after, DAYS)
    assert scored[0].actual_mw == 99999
    assert scored[0].prediction_mw == 12201


def test_missing_or_future_ndf_does_not_change_baseline():
    stamp = midnight(DAYS[0])
    limit = cutoff(DAYS[0])
    raw = sample()
    eligible = Reading("NDF", stamp, 12000, limit, limit)
    late = Reading("NDF", stamp + HALF, 20000, limit + HALF, limit + HALF)
    scores = evaluate(History([*raw, eligible, late]), DAYS)
    assert scores[0].ndf_mw == 12000 and scores[1].ndf_mw is None
    assert audit(scores[1])["ndf_mw"] is None
    comparisons = compare(scores)
    assert comparisons["weekly_all"]["n"] == 190
    assert comparisons["weekly_matched"]["n"] == comparisons["ndf_matched"]["n"] == 1
    assert compare(scores[1:])["ndf_matched"]["mae"] is None
    assert len(groups(scores)["hour/01"]) == 6
    assert len(groups(scores)["season/spring"]) == 190


@pytest.mark.parametrize("dates", [(TEST_START,), DAYS[::-1], (DAYS[0], DAYS[0]), ()])
def test_no_holdout_or_unordered_origins_even_before_reading_files(dates, tmp_path):
    with pytest.raises(ValueError):
        dataset(tmp_path / "does-not-exist", dates)
    with pytest.raises(ValueError):
        list(folds(History([]), dates))


def test_predictor_contract_and_frame_integrity():
    history = History(sample())
    with pytest.raises(ValueError):
        evaluate(history, DAYS, lambda fold: weekly(fold)[:-1])
    with pytest.raises(ValueError, match="Non-finite"):
        evaluate(history, DAYS, lambda fold: [float("inf")] * len(fold.forecast))
    with pytest.raises(ValueError, match="Missing scoring"):
        evaluate(History(sample()[:-1]), DAYS)


def test_metric_sign_and_percentage():
    scores = metrics([(100, 110), (200, 180)])
    assert scores == {
        "n": 2,
        "mae": 15,
        "rmse": pytest.approx(250**0.5),
        "mape_pct": 10,
        "bias": -5,
    }
