"""One CPU image for Processing, custom Training, Evaluation and Batch Transform."""

import csv
import hashlib
import io
import json
import math
import os
import sys
import tarfile
import time
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path("/opt/ml/processing")
MODEL = Path("/opt/ml/model")
LONDON = ZoneInfo("Europe/London")
COLUMNS = (
    "lag_2d_mw lag_7d_mw holiday_ew holiday_scotland hour_sin hour_cos year_sin year_cos "
    "bst fold lag_2d_adjusted lag_7d_adjusted mon tue wed thu fri sat sun"
).split()


def dump(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, allow_nan=False, sort_keys=True), encoding="utf8")


def split(data):
    if data["columns"] != COLUMNS:
        raise ValueError("Feature order changed")
    groups = {"train": [], "validation": [], "batch": []}
    start = datetime(2026, 6, 1, tzinfo=LONDON)
    intervals = {
        "train": (datetime(2025, 1, 8, tzinfo=LONDON), start - timedelta(days=1)),
        "validation": (start, start + timedelta(days=14)),
        "batch": (start + timedelta(days=14), start + timedelta(days=15)),
    }
    frontier = (start - timedelta(days=1)).replace(hour=9).timestamp()
    for kind, ts, cutoff, available, receipt, y, *x in data["rows"]:
        first, end = intervals[kind]
        expected = first.timestamp() + len(groups[kind]) * 1800
        limit = (datetime.fromtimestamp(ts, LONDON) - timedelta(days=1)).replace(
            hour=9, minute=0, second=0
        )
        if ts != expected or ts >= end.timestamp() or cutoff != limit.timestamp():
            raise ValueError("Unexpected settlement period or cutoff")
        if not 0 < available <= cutoff:
            raise ValueError("Late input")
        if len(x) != len(COLUMNS) or not all(map(math.isfinite, x)) or min(x[:2]) <= 0:
            raise ValueError("Invalid features")
        if kind == "batch":
            if receipt is not None or y is not None:
                raise ValueError("Batch labels are forbidden")
            groups[kind].append(x)
        else:
            if not math.isfinite(y) or y <= 0 or not receipt >= ts + 1800:
                raise ValueError("Invalid target")
            if kind == "train" and receipt > frontier:
                raise ValueError("Training label crossed forecast origin")
            groups[kind].append([y, *x])
    for kind, (first, end) in intervals.items():
        if len(groups[kind]) * 1800 != end.timestamp() - first.timestamp():
            raise ValueError("Incomplete " + kind)
    return groups


def process():
    raw = (ROOT / "input/fold.json").read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != os.environ["INPUT_SHA256"]:
        raise ValueError("Unexpected dataset")
    data = json.loads(raw)
    parts = split(data)
    meta = {k: data[k] for k in ("policy", "snapshot")}
    meta.update(sha256=digest, revision=os.environ["SOURCE_REVISION"], columns=COLUMNS)
    for name, rows in parts.items():
        dest = ROOT / name
        dest.mkdir(parents=True, exist_ok=True)
        with (dest / "rows.csv").open("w", newline="") as f:
            csv.writer(f, lineterminator="\n").writerows(rows)
        if name != "batch":
            dump(dest / "meta.json", meta)
        print(name, len(rows))


def train():
    import numpy as np
    import xgboost as xgb

    folder = Path("/opt/ml/input/data/train")
    data = np.loadtxt(folder / "rows.csv", delimiter=",")
    meta = json.loads((folder / "meta.json").read_bytes())
    params = meta["policy"]["params"].copy()
    rounds = params.pop("n_estimators")
    if not 1 <= rounds <= 240 or not 1 <= params["max_depth"] <= 7:
        raise ValueError("Outside fixed training envelope")
    tree = xgb.train(
        dict(params, objective="reg:squarederror", tree_method="hist", seed=317, nthread=2),
        xgb.DMatrix(data[:, 1:], label=data[:, 0]),
        num_boost_round=rounds,
    )
    MODEL.mkdir(parents=True, exist_ok=True)
    tree.save_model(MODEL / "model.ubj")
    dump(MODEL / "meta.json", meta)


def accepted(report, policy):
    return int(
        report["mae"] < report["weekly_mae"] * (1 - policy["margin"])
        and abs(report["bias"]) <= policy["bias"]
        and report["latency_ms"] <= policy["latency_ms"]
    )


def evaluate():
    import numpy as np
    import xgboost as xgb

    folder = ROOT / "validation"
    meta = json.loads((folder / "meta.json").read_bytes())
    model = xgb.Booster(params={"nthread": 2})
    with tarfile.open(ROOT / "model/model.tar.gz") as archive:
        if json.load(archive.extractfile("meta.json")) != meta:
            raise ValueError("Model and validation lineage differ")
        model.load_model(bytearray(archive.extractfile("model.ubj").read()))
    array = np.loadtxt(folder / "rows.csv", delimiter=",")
    actual = array[:, 0]
    x = np.ascontiguousarray(array[:, 1:])
    start = time.perf_counter()
    pred = model.inplace_predict(x)
    latency = (time.perf_counter() - start) * 1000
    if pred.shape != actual.shape or not np.isfinite(pred).all() or min(pred) <= 0:
        raise ValueError("Invalid predictions")
    report = dict(
        mae=float(np.mean(abs(pred - actual))),
        weekly_mae=float(np.mean(abs(x[:, 1] - actual))),
        bias=float(np.mean(pred - actual)),
        latency_ms=latency,
        count=len(actual),
        lineage=meta,
    )
    report["passed"] = accepted(report, meta["policy"])
    dump(ROOT / "report/metrics.json", report)
    print(json.dumps(report))


def predict(model, body):
    import numpy as np

    rows = np.loadtxt(io.BytesIO(body), delimiter=",", ndmin=2, comments=None)
    if not rows.size or rows.shape[1] != len(COLUMNS) or not np.isfinite(rows).all():
        raise ValueError("Bad prediction input")
    values = model.inplace_predict(rows)
    if not np.isfinite(values).all() or min(values) <= 0:
        raise ValueError("Invalid predictions")
    return "\n".join(f"{v:.4f}" for v in values).encode()


def serve():
    import xgboost as xgb

    model = xgb.Booster(params={"nthread": 2})
    model.load_model(MODEL / "model.ubj")

    class Handler(BaseHTTPRequestHandler):
        def reply(self, payload):
            self.send_response(200)
            self.send_header("Content-Type", "text/csv")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self):
            if self.path == "/ping":
                self.reply(b"ok")
            else:
                self.send_error(404)

        def do_POST(self):
            if self.path != "/invocations":
                return self.send_error(404)
            if self.headers.get_content_type() != "text/csv":
                return self.send_error(415)
            try:
                size = int(self.headers.get("Content-Length", 0))
                if not 0 < size <= 1048576:
                    return self.send_error(413)
                self.reply(predict(model, self.rfile.read(size)))
            except ValueError:
                self.send_error(400)

    HTTPServer(("0.0.0.0", 8080), Handler).serve_forever()


if __name__ == "__main__":
    {"process": process, "train": train, "evaluate": evaluate, "serve": serve}[sys.argv[1]]()
