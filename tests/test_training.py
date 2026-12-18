import json
from dataclasses import replace
from datetime import date

import numpy as np
import pytest

from driftwatt import holdout, train
from driftwatt.clock import DAY, HALF, cutoff, midnight, periods
from driftwatt.design import COLUMNS, Design, training, window
from driftwatt.development import TEST_END, TEST_START
from driftwatt.evaluation import report
from driftwatt.features import SCOTLAND_ANNOUNCEMENT, History
from driftwatt.models import NAMES, fit, restore
from driftwatt.training_data import dates, requests, split
from driftwatt.validation import Reading

FIRST = date(2026, 6, 10)


def history_rows():
    return [
        Reading("INDO", stamp, 20000 + i + day.day * 100, stamp + HALF, stamp + HALF, i)
        for day in dates(FIRST - 7 * DAY, FIRST + 6 * DAY)
        for stamp, i in periods(day).items()
    ]


def test_development_requests_and_holdout_partition():
    assert set(requests(True)).isdisjoint(requests(False))
    assert max(end for _, end in requests(False).values()) == TEST_START - DAY
    assert min(start for start, _ in requests(True).values()) == TEST_START
    assert max(end for _, end in requests(True).values()) == TEST_END
    assert len(split(False)[2]) == 56
    assert len(split(True)[2]) == 91


def test_projection_excludes_benchmark_label_and_weather():
    stamp = midnight(FIRST)
    observed = history_rows()
    ndf = Reading("NDF", stamp, 22222, cutoff(FIRST), cutoff(FIRST))
    weather = Reading(
        "weighted", stamp, 14, cutoff(FIRST), cutoff(FIRST), nominal_at=stamp - 2 * DAY
    )
    original = Design.create(History(observed), FIRST, FIRST)
    altered = [replace(r, value=r.value + 5000) if r.valid_time >= stamp else r for r in observed]
    changed = Design.create(History([*altered, ndf, weather]), FIRST, FIRST)
    np.testing.assert_array_equal(original.x, changed.x)
    assert changed.x.shape == (48, len(COLUMNS))
    assert "temperature_c" in changed.rows[0].inputs
    assert "temperature_c" not in COLUMNS


def test_purged_prefix_ignores_late_corrections_and_validation_values():
    raw = history_rows()
    origin = FIRST + 4 * DAY
    design = Design.create(History(raw), FIRST, FIRST + 6 * DAY)
    late = cutoff(origin) + HALF
    added = replace(
        next(r for r in raw if r.valid_time == midnight(FIRST)),
        available_at=late,
        ingested_at=late,
        value=99999,
    )
    w = window(History(raw + [added]), design, origin, origin + 2 * DAY)
    assert w.train_x.shape == (3 * 48, len(COLUMNS))
    assert w.train_y[0] == 21001
    assert w.train_y[-1] == 21248
    assert w.forecast.rows[0].target == origin
    with pytest.raises(ValueError, match="Holdout"):
        training(History(raw), design, TEST_START + DAY)
    with pytest.raises(ValueError, match="overlaps"):
        window(History(raw), design, origin, TEST_START)


def test_2026_holiday_revision():
    d = FIRST + 5 * DAY
    row = Design.create(History(history_rows()), d, d).rows[0]
    assert row.inputs["holiday_scotland"].available_at == SCOTLAND_ANNOUNCEMENT
    assert row.inputs["holiday_scotland"].value == 1
    assert row.inputs["holiday_ew"].value == 0


@pytest.mark.parametrize(
    "name,params",
    [
        ("ridge", {"alpha": 1.0}),
        (
            "xgboost",
            {"n_estimators": 6, "max_depth": 3, "learning_rate": 0.1, "min_child_weight": 5},
        ),
        ("pytorch", {"lr": 0.002, "width": 32, "epochs": 2, "decay": 0.001}),
    ],
)
def test_model_reload_and_explanations(name, params, tmp_path):
    h = History(history_rows())
    frame = Design.create(h, FIRST, FIRST + 6 * DAY)
    x, y = training(h, frame, FIRST + 5 * DAY)
    model = fit(name, params, x, y)
    pred = model.predict(frame.x)
    model.save(tmp_path)
    loaded = restore(tmp_path, name, params)
    np.testing.assert_allclose(loaded.predict(frame.x), pred, atol=0.01, rtol=0)
    if name == "xgboost":
        values = loaded.shap(frame.x)
        assert values.shape == (len(frame.rows), len(COLUMNS) + 1)
        np.testing.assert_allclose(values.sum(axis=1), pred, atol=0.25, rtol=0)
    else:
        np.testing.assert_allclose(loaded.mean, x.mean(axis=0))
        with pytest.raises(TypeError):
            loaded.shap(frame.x)
    with pytest.raises(ValueError):
        loaded.predict(frame.x[:, :-1])


def test_evaluation_incomplete_ndf(tmp_path):
    first = midnight(FIRST)
    ndf = Reading("NDF", first, 22222, cutoff(FIRST), cutoff(FIRST))
    h = History([*history_rows(), ndf])
    design = Design.create(h, FIRST, FIRST)
    report(tmp_path, h, design.rows, {n: np.full(48, 22000.0) for n in NAMES})
    summary = json.loads((tmp_path / "metrics.json").read_bytes())
    assert summary["overall"]["all"]["pytorch"]["n"] == 48
    assert summary["overall"]["matched"]["xgboost"]["n"] == 1
    assert summary["hour/01"]["matched"]["ndf"]["mae"] is None
    assert summary["season/summer"]["matched"]["weekly"]["n"] == 1


def test_holdout_requires_freeze_and_unmodified_artifacts(tmp_path, monkeypatch):
    lock = tmp_path / "freeze.json"
    monkeypatch.setattr(holdout, "FREEZE", lock)
    monkeypatch.setattr(holdout, "ARTIFACTS", tmp_path)
    monkeypatch.setattr(holdout, "inputs", lambda: {})
    with pytest.raises(RuntimeError):
        holdout.verify()
    artifact = tmp_path / "fake.pt"
    artifact.write_bytes(b"first")
    lock.write_text(
        json.dumps(
            {"columns": COLUMNS, "inputs": {}, "artifacts": {"fake.pt": train.digest(artifact)}}
        )
    )
    holdout.verify()
    artifact.write_bytes(b"changed")
    with pytest.raises(ValueError, match="Artifact"):
        holdout.verify()
    monkeypatch.setattr(train, "FREEZE", lock)
    with pytest.raises(RuntimeError, match="frozen"):
        train.main()
