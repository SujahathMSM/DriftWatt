"""Three deterministic CPU regressors, each fitted from scratch on a single fold."""

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import optuna
import torch
import xgboost as xgb
from sklearn.linear_model import Ridge
from sklearn.preprocessing import StandardScaler
from torch import nn

from driftwatt.design import COLUMNS, Matrix

NAMES = ("ridge", "xgboost", "pytorch")
SEED = 317
TRIALS = 6
type Params = dict[str, float | int]


def parameters(name: str, trial: optuna.Trial) -> Params:
    if name == "ridge":
        return {"alpha": trial.suggest_float("alpha", 0.1, 1000, log=True)}
    if name == "xgboost":
        return {
            "n_estimators": trial.suggest_int("n_estimators", 80, 240, step=40),
            "max_depth": trial.suggest_int("max_depth", 3, 7),
            "learning_rate": trial.suggest_float("learning_rate", 0.03, 0.15, log=True),
            "min_child_weight": trial.suggest_int("min_child_weight", 5, 30),
        }
    if name == "pytorch":
        return {
            "width": trial.suggest_categorical("width", [32, 64]),
            "epochs": trial.suggest_categorical("epochs", [20, 35]),
            "lr": trial.suggest_float("lr", 0.001, 0.005, log=True),
            "decay": trial.suggest_float("decay", 1e-5, 0.01, log=True),
        }
    raise ValueError(name)


def network(width: int) -> nn.Sequential:
    return nn.Sequential(
        nn.Linear(len(COLUMNS), width),
        nn.ReLU(),
        nn.Linear(width, width // 2),
        nn.ReLU(),
        nn.Linear(width // 2, 1),
    )


@dataclass
class Regressor:
    name: str
    params: Params
    model: Ridge | xgb.XGBRegressor | nn.Sequential
    mean: Matrix
    scale: Matrix
    center: float
    spread: float

    def predict(self, x: Matrix) -> Matrix:
        if x.ndim != 2 or x.shape[1] != len(COLUMNS) or not np.isfinite(x).all():
            raise ValueError("Invalid input matrix")
        z = (x - self.mean) / self.scale
        if isinstance(self.model, nn.Sequential):
            with torch.inference_mode():
                estimate = self.model(torch.tensor(z, dtype=torch.float32)).flatten().numpy()
        else:
            estimate = self.model.predict(z)
        result = np.asarray(estimate, dtype=np.float64) * self.spread + self.center
        if result.shape != (len(x),) or not np.isfinite(result).all():
            raise ValueError("Invalid prediction")
        return result

    def shap(self, x: Matrix) -> Matrix:
        if not isinstance(self.model, xgb.XGBRegressor):
            raise TypeError("TreeSHAP requires the tree regressor")
        contributions = self.model.get_booster().predict(xgb.DMatrix(x), pred_contribs=True)
        out = np.asarray(contributions, dtype=np.float64)
        np.testing.assert_allclose(out.sum(axis=1), self.predict(x), atol=0.25, rtol=0)
        return out

    def save(self, folder: Path) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        if isinstance(self.model, xgb.XGBRegressor):
            self.model.save_model(folder / "xgboost.ubj")
        elif isinstance(self.model, nn.Sequential):
            torch.save(self.model.state_dict(), folder / "pytorch.pt")
        else:
            np.savez(folder / "ridge.npz", coef=self.model.coef_, intercept=self.model.intercept_)
        np.savez(
            folder / f"{self.name}_transform.npz",
            mean=self.mean,
            scale=self.scale,
            center=self.center,
            spread=self.spread,
            columns=np.array(COLUMNS),
        )


def restore(folder: Path, name: str, params: Params) -> Regressor:
    with np.load(folder / f"{name}_transform.npz", allow_pickle=False) as meta:
        if tuple(meta["columns"]) != COLUMNS:
            raise ValueError("Feature order changed")
        model: Ridge | xgb.XGBRegressor | nn.Sequential
        if name == "ridge":
            model = Ridge(alpha=params["alpha"])
            with np.load(folder / "ridge.npz", allow_pickle=False) as weights:
                model.coef_ = weights["coef"]
                model.intercept_ = float(weights["intercept"])
                model.n_features_in_ = len(COLUMNS)
        elif name == "pytorch":
            model = network(int(params["width"]))
            model.load_state_dict(
                torch.load(folder / "pytorch.pt", weights_only=True, map_location="cpu")
            )
            model.eval()
        elif name == "xgboost":
            model = xgb.XGBRegressor(n_jobs=2)
            model.load_model(folder / "xgboost.ubj")
        else:
            raise ValueError(name)
        return Regressor(
            name,
            params,
            model,
            meta["mean"],
            meta["scale"],
            float(meta["center"]),
            float(meta["spread"]),
        )


def fit(name: str, params: Params, x: Matrix, y: Matrix) -> Regressor:
    if len(x) != len(y) or not len(y) or not np.isfinite(x).all() or not np.isfinite(y).all():
        raise ValueError("Invalid training data")
    if name == "xgboost":
        tree = xgb.XGBRegressor(
            objective="reg:squarederror", tree_method="hist", n_jobs=2, random_state=SEED, **params
        )
        tree.fit(x, y)
        return Regressor(name, params, tree, np.zeros(x.shape[1]), np.ones(x.shape[1]), 0.0, 1.0)
    scaler = StandardScaler().fit(x)
    z = scaler.transform(x)
    if name == "ridge":
        linear = Ridge(alpha=params["alpha"], solver="cholesky").fit(z, y)
        return Regressor(name, params, linear, scaler.mean_, scaler.scale_, 0.0, 1.0)
    if name != "pytorch":
        raise ValueError(name)
    torch.manual_seed(SEED)
    torch.set_num_threads(1)
    torch.use_deterministic_algorithms(True)
    net = network(int(params["width"]))
    center, spread = float(y.mean()), float(y.std()) or 1.0
    inputs = torch.tensor(z, dtype=torch.float32)
    targets = torch.tensor((y - center) / spread, dtype=torch.float32)
    optimizer = torch.optim.AdamW(net.parameters(), lr=params["lr"], weight_decay=params["decay"])
    for _ in range(int(params["epochs"])):
        # Only shuffle batches inside the fixed, chronological training prefix.
        order = torch.randperm(len(inputs))
        for offset in range(0, len(order), 512):
            indices = order[offset : offset + 512]
            optimizer.zero_grad(set_to_none=True)
            loss = nn.functional.mse_loss(net(inputs[indices]).flatten(), targets[indices])
            loss.backward()  # type: ignore[no-untyped-call]
            optimizer.step()
    net.eval()
    return Regressor(name, params, net, scaler.mean_, scaler.scale_, center, spread)
