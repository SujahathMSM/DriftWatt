"""Native, checksummed bundles in MLflow. Never unpickle arbitrary Python objects."""

import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any

from mlflow import MlflowClient
from mlflow.exceptions import MlflowException

from driftwatt.models import NAMES, Params, Regressor, restore
from driftwatt.train import ARTIFACTS, REPORT, digest

NAME = "driftwatt-gb"
EXPERIMENT = "driftwatt"
BASE_COMMIT = "0e3e449b7ccf2868b25acb1be5e5bd5fb78e4b17"


def client() -> MlflowClient:
    path = Path("artifacts/registry").resolve()
    uri = os.getenv("MLFLOW_TRACKING_URI")
    if not uri:
        path.mkdir(parents=True, exist_ok=True)
        uri = f"sqlite:///{(path / 'tracking.db').as_posix()}"
    return MlflowClient(tracking_uri=uri, registry_uri=uri)


def publish(
    folder: Path,
    name: str,
    params: Params,
    tags: dict[str, str],
    scores: dict[str, float],
    extra: Path | None = None,
) -> str:
    if not re.fullmatch("[a-f0-9]{40}", tags["commit"]) or not tags["data_version"]:
        raise ValueError("Missing lineage")
    c = client()
    exp = c.get_experiment_by_name(EXPERIMENT)
    location = (
        None
        if os.getenv("MLFLOW_TRACKING_URI")
        else Path("artifacts/registry/files").resolve().as_uri()
    )
    eid = exp.experiment_id if exp else c.create_experiment(EXPERIMENT, artifact_location=location)
    tags = {**tags, "family": name, "mlflow.source.git.commit": tags["commit"]}
    try:
        c.create_registered_model(NAME)
    except MlflowException as err:
        if err.error_code != "RESOURCE_ALREADY_EXISTS":
            raise
    run = c.create_run(eid, tags=tags, run_name=f"{name}-{tags['status']}")
    rid = run.info.run_id
    try:
        for key, val in params.items():
            c.log_param(rid, key, val)
        for key, value in scores.items():
            c.log_metric(rid, key, float(value))
        blob: dict[str, Any] = {"params": params, "name": name, "files": {}}
        for path in sorted(folder.glob(name + "*")):
            if path.suffix not in (".pt", ".npz", ".ubj"):
                continue
            blob["files"][path.name] = digest(path)
            c.log_artifact(rid, str(path), "bundle")
        if not blob["files"]:
            raise ValueError("Empty model")
        c.log_dict(rid, blob, "bundle/metadata.json")
        if extra:
            c.log_artifact(rid, str(extra), "lineage")
        version = c.create_model_version(
            NAME, run.info.artifact_uri.rstrip("/") + "/bundle", run_id=rid, tags=tags
        )
        c.set_terminated(rid)
        return str(version.version)
    except Exception:
        c.set_terminated(rid, status="FAILED")
        raise


def fetch(version: str, *, research: bool = False) -> tuple[Regressor, dict[str, Any]]:
    c = client()
    item = c.get_model_version(NAME, version)
    if not item.run_id:
        raise ValueError("Version is missing its training run")
    tags = dict(item.tags)
    if not research and (tags.get("status") != "passed" or tags.get("family") != "xgboost"):
        raise ValueError("Blocked model version")
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(c.download_artifacts(item.run_id, "bundle", tmp))
        metadata = json.loads((folder / "metadata.json").read_bytes())
        files = {p.name for p in folder.iterdir() if p.name != "metadata.json"}
        if (
            not files
            or set(metadata["files"]) != files
            or metadata["name"] != tags["family"]
            or any(
                Path(k).name != k or digest(folder / k) != v for k, v in metadata["files"].items()
            )
        ):
            raise ValueError("Corrupt model")
        return restore(folder, metadata["name"], metadata["params"]), tags


def register_research() -> None:
    from driftwatt.holdout import verify

    frozen = verify()
    pointer = Path("data/snapshots/phase3.dvc")
    dvc_id = pointer.read_text().split("md5: ")[1].split()[0]
    validation = json.loads((REPORT / "validation/metrics.json").read_bytes())["overall"]["all"]
    final = json.loads((REPORT / "test/metrics.json").read_bytes())["overall"]["all"]
    c = client()
    for name in NAMES:
        existing = c.search_model_versions(f"name='{NAME}'")
        key = digest(ARTIFACTS / "freeze.json")
        found = [
            v for v in existing if v.tags.get("freeze") == key and v.tags.get("family") == name
        ]
        if found:
            version = str(found[0].version)
        else:
            scores = {
                f"{stage}_{k}": v
                for stage, m in (("validation", validation), ("test", final))
                for k, v in m[name].items()
            }
            version = publish(
                ARTIFACTS,
                name,
                frozen["params"][name],
                {
                    "status": "quarantined" if name == "pytorch" else "research",
                    "commit": BASE_COMMIT,
                    "data_version": dvc_id,
                    "freeze": key,
                    "trained_through": frozen["fit_through"],
                },
                scores,
                ARTIFACTS / "freeze.json",
            )
        fetch(version, research=True)
        print(name, version, flush=True)


if __name__ == "__main__":
    register_research()
