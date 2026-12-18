"""Verify offline release preparation on a disposable copy."""

import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from scripts.audit_release import findings
from scripts.prepare_gitops import prepare


def test_overlay_and_private_images_are_independent(tmp_path):
    root = tmp_path / "deployment"
    shutil.copytree("deployment", root)
    base = root / "k3s/kustomization.yaml"
    original = base.read_bytes()
    api, worker = ("sha256:" + c * 64 for c in "ab")
    prepare("Example/DriftWatt", api, worker, root)
    app = yaml.safe_load((root / "application.yaml").read_bytes())["spec"]
    assert app["source"]["repoURL"] == "https://github.com/Example/DriftWatt.git"
    assert "automated" not in app["syncPolicy"]
    path = tmp_path / app["source"]["path"]
    output = subprocess.check_output(["kubectl", "kustomize", str(path)]).decode()
    assert output.count("ghcr.io/example/driftwatt-api@" + api) == 1
    assert output.count("ghcr.io/example/driftwatt-worker@" + worker) == 10
    assert "driftwatt.local/" not in output and base.read_bytes() == original


@pytest.mark.parametrize(
    "repository,first,second",
    [
        ("https://example.org/repo", "a" * 64, "b" * 64),
        ("owner/repo", "latest", "b" * 64),
        ("owner/repo", "a" * 64, "a" * 64),
    ],
)
def test_invalid_release_writes_nothing(tmp_path, repository, first, second):
    with pytest.raises(ValueError):
        prepare(repository, "sha256:" + first, "sha256:" + second, tmp_path)
    assert not list(tmp_path.iterdir())


def test_redacted_repository_checks():
    for path in [".runtime/a", "ops/.env", "backup.tfstate", "id_ed25519", "data/raw/a"]:
        assert findings(path, b"safe") == ["private file"]
    for value in [b"ghp_" + b"x" * 35, b"password='" + b"a" * 20 + b"'", b"192." + b"168.1.106"]:
        assert findings("test.py", value)
    assert not findings("data/snapshots/phase3.dvc", b"outs: []")


def test_live_release_is_reproducible_and_scoped(tmp_path):
    project = yaml.safe_load(Path("deployment/project.yaml").read_bytes())["spec"]
    app = yaml.safe_load(Path("deployment/application.yaml").read_bytes())
    source = app["spec"]["source"]
    assert project["sourceRepos"] == [source["repoURL"]]
    assert project["destinations"] == [app["spec"]["destination"]]
    assert app["spec"]["project"] == "driftwatt"
    assert source["targetRevision"] == "main"
    assert source["path"] == "deployment/release"
    assert not project["clusterResourceWhitelist"]
    allowed = {(x["group"], x["kind"]) for x in project["namespaceResourceWhitelist"]}
    assert ("", "Secret") not in allowed
    assert all("*" not in item for item in allowed)
    render = subprocess.check_output(["kubectl", "kustomize", source["path"]])
    manifests = list(yaml.safe_load_all(render))
    mlflow = next(
        obj
        for obj in manifests
        if obj["kind"] == "Deployment" and obj["metadata"]["name"] == "mlflow"
    )
    server = mlflow["spec"]["template"]["spec"]["containers"][0]
    settings = {var["name"]: var.get("value") for var in server["env"]}
    assert settings["MLFLOW_SERVER_ENABLE_JOB_EXECUTION"] == "false"
    for item in manifests:
        assert item["metadata"]["namespace"] == "driftwatt"
        assert (item["apiVersion"].rpartition("/")[0], item["kind"]) in allowed
    overlay = yaml.safe_load(Path(source["path"], "kustomization.yaml").read_bytes())
    digests = {i["name"]: i["digest"] for i in overlay["images"]}
    shutil.copy("deployment/application.template.yaml", tmp_path)
    prepare(
        "SujahathMSM/DriftWatt",
        digests["driftwatt.local/api"],
        digests["driftwatt.local/worker"],
        tmp_path,
        automated=True,
    )
    assert yaml.safe_load((tmp_path / "application.yaml").read_bytes()) == app
    assert yaml.safe_load((tmp_path / "release/kustomization.yaml").read_bytes()) == overlay
    assert app["spec"]["syncPolicy"]["automated"] == {"prune": False, "selfHeal": True}
