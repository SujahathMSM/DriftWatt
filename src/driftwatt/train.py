"""Fixed-budget rolling validation, refit and freeze before test access."""

import hashlib
import json
from pathlib import Path

import numpy as np
import optuna

from driftwatt.clock import DAY, cutoff
from driftwatt.design import COLUMNS, Matrix, Window, development, training, window
from driftwatt.development import TEST_START
from driftwatt.features import History
from driftwatt.models import NAMES, SEED, TRIALS, Params, fit, parameters, restore
from driftwatt.training_data import STARTS, WINDOW, manifest, readings

ARTIFACTS = Path("artifacts/phase3")
FREEZE = ARTIFACTS / "freeze.json"
REPORT = Path("data/processed/phase3")


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def inputs() -> dict[str, str]:
    files = [manifest(False), Path("uv.lock")]
    files.extend(
        Path("src/driftwatt") / f"{name}.py"
        for name in (
            "features",
            "design",
            "training_data",
            "models",
            "train",
            "clock",
            "validation",
        )
    )
    return {p.as_posix(): digest(p) for p in files}


def tune(name: str, windows: list[Window]) -> tuple[Params, Matrix, list[dict[str, object]]]:
    trial_predictions = []
    log = []

    def objective(trial: optuna.Trial) -> float:
        params = parameters(name, trial)
        predictions = []
        losses = []
        for w in windows:
            model = fit(name, params, w.train_x, w.train_y)
            pred = model.predict(w.forecast.x)
            predictions.append(pred)
            losses.append(np.abs(w.actual - pred))
        mae = float(np.concatenate(losses).mean())
        log.append(
            {
                "trial": trial.number,
                "params": params,
                "mae": mae,
                "mae_by_window": [float(loss.mean()) for loss in losses],
            }
        )
        trial_predictions.append(np.concatenate(predictions))
        print(f"{name} {trial.number + 1}/{TRIALS}: {mae:.2f} MW", flush=True)
        return mae

    study = optuna.create_study(
        direction="minimize", sampler=optuna.samplers.RandomSampler(seed=SEED)
    )
    study.optimize(objective, n_trials=TRIALS)
    return study.best_params, trial_predictions[study.best_trial.number], log


def main() -> None:
    if FREEZE.exists() or manifest(True).exists():
        raise RuntimeError("Run already frozen or test acquired. Do not tune against the holdout.")
    optuna.logging.set_verbosity(optuna.logging.WARNING)
    from driftwatt.evaluation import report

    history = History(readings())
    design = development(history)
    folds = [window(history, design, s, s + (WINDOW - 1) * DAY) for s in STARTS]
    x, y = training(history, design, TEST_START)
    print("Training rows by origin:", [len(w.train_y) for w in folds], "refit", len(y), flush=True)
    config = {}
    predictions = {}
    logs = {}
    for name in NAMES:
        params, pred, log = tune(name, folds)
        config[name] = params
        predictions[name] = pred
        logs[name] = log
        final = fit(name, params, x, y)
        final.save(ARTIFACTS)
        restored = restore(ARTIFACTS, name, params)
        np.testing.assert_allclose(final.predict(x[-128:]), restored.predict(x[-128:]), rtol=1e-6)
        if name == "xgboost":
            restored.shap(x[-128:])
    rows = [row for w in folds for row in w.forecast.rows]
    scores = report(REPORT / "validation", history, rows, predictions)
    winner = min(NAMES, key=lambda n: float(scores[n]["mae"]))
    results = {
        "seed": SEED,
        "trials": TRIALS,
        "params": config,
        "winner": winner,
        "selection": "pooled rolling validation MAE",
        "columns": COLUMNS,
        "training_samples": len(y),
        "refit_cutoff": cutoff(TEST_START).isoformat(),
        "fit_through": str(TEST_START - 2 * DAY),
        "windows": [
            {"start": str(w.origin), "train": len(w.train_y), "valid": len(w.actual)} for w in folds
        ],
        "inputs": inputs(),
        "artifacts": {
            p.name: digest(p) for p in ARTIFACTS.iterdir() if p.suffix in {".npz", ".pt", ".ubj"}
        },
    }
    (REPORT / "trials.json").write_text(json.dumps(logs, indent=2), encoding="utf8")
    FREEZE.write_text(json.dumps(results, indent=2), encoding="utf8")
    print("Frozen validation selection:", winner, flush=True)


if __name__ == "__main__":
    main()
