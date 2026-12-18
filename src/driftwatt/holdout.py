"""Score the previously sealed quarter using only frozen model artifacts."""

import csv
import json
from pathlib import Path
from typing import Any

import numpy as np

from driftwatt.design import COLUMNS, Design
from driftwatt.development import TEST_END, TEST_START
from driftwatt.evaluation import report
from driftwatt.features import History
from driftwatt.models import NAMES, Regressor, restore
from driftwatt.train import ARTIFACTS, FREEZE, REPORT, digest, inputs
from driftwatt.training_data import manifest, prepare, readings


def verify() -> dict[str, Any]:
    if not FREEZE.exists():
        raise RuntimeError("Run development training and freeze first")
    config: dict[str, Any] = json.loads(FREEZE.read_bytes())
    if config["inputs"] != inputs() or tuple(config["columns"]) != COLUMNS:
        raise ValueError("Training inputs have changed")
    for name, checksum in config["artifacts"].items():
        if digest(ARTIFACTS / name) != checksum:
            raise ValueError(f"Artifact changed: {name}")
    return config


def explain(model: Regressor, design: Design, folder: Path) -> None:
    contributions = model.shap(design.x)
    with (folder / "shap.csv").open("w", newline="", encoding="utf8") as stream:
        writer = csv.writer(stream)
        writer.writerow(["utc", *COLUMNS, "base_mw"])
        for row, values in zip(design.rows, contributions, strict=True):
            writer.writerow([row.valid_time.isoformat(), *values])
    importance = np.abs(contributions[:, :-1]).mean(axis=0)
    order = np.argsort(-importance)
    summary = {
        "mean_abs_shap_mw": {COLUMNS[i]: float(importance[i]) for i in order},
        "max_additivity_error_mw": float(
            np.abs(contributions.sum(axis=1) - model.predict(design.x)).max()
        ),
    }
    (folder / "shap.json").write_text(json.dumps(summary, indent=2), encoding="utf8")


def main() -> None:
    config = verify()
    folder = REPORT / "test"
    receipt = folder / "receipt.json"
    if receipt.exists():
        prior = json.loads(receipt.read_bytes())
        if prior["freeze"] != digest(FREEZE) or prior["test"] != digest(manifest(True)):
            raise ValueError("Frozen holdout run has changed")
    print("Locked selection:", config["winner"], flush=True)
    prepare(test=True)
    history = History(readings() + readings(test=True))
    design = Design.create(history, TEST_START, TEST_END)
    models = {name: restore(ARTIFACTS, name, config["params"][name]) for name in NAMES}
    predictions = {name: model.predict(design.x) for name, model in models.items()}
    report(folder, history, design.rows, predictions)
    explain(models["xgboost"], design, folder)
    receipt.write_text(
        json.dumps(
            {
                "freeze": digest(FREEZE),
                "test": digest(manifest(True)),
                "predictions": digest(folder / "forecasts.csv"),
            },
            indent=2,
        ),
        encoding="utf8",
    )


if __name__ == "__main__":
    main()
