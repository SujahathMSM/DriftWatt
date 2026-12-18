"""Exercise the deployment as rendered by the kubectl built-in Kustomize."""

import json
import re
import subprocess
from pathlib import Path

import yaml

from driftwatt.operations.supervisor import SCHEDULE
from scripts.render_k3s import render


def test_local_imports_and_single_scheduler():
    tag = "0123456789abcdef"
    for activate in (False, True):
        output = render(tag, start_jobs=activate)
        assert "replace-sha" not in output
        for obj in yaml.safe_load_all(output):
            if obj["kind"] not in {"CronJob", "Job", "Rollout", "Deployment"}:
                continue
            spec = obj["spec"]
            if obj["kind"] == "CronJob":
                assert spec["suspend"] == (not activate or obj["metadata"]["name"] == "rollback")
                spec = spec["jobTemplate"]["spec"]
            pod = spec["template"]["spec"]
            for container in pod["containers"] + pod.get("initContainers", []):
                if container["image"].startswith("driftwatt.local/"):
                    assert container["image"].endswith(":" + tag)
                    assert container["imagePullPolicy"] == "Never"


def test_rendered_resources_and_permissions():
    rendered = subprocess.check_output(["kubectl", "kustomize", "deployment/k3s"])
    docs = list(yaml.safe_load_all(rendered))
    resources = {(d["kind"], d["metadata"]["name"]): d for d in docs}
    assert len(docs) == len(resources)
    assert all(d["metadata"]["namespace"] == "driftwatt" for d in docs)
    assert not any(kind in {"Secret", "Ingress"} for kind, _ in resources)
    for (kind, name), obj in resources.items():
        if kind == "PersistentVolumeClaim":
            annotations = obj["metadata"]["annotations"]
            assert annotations["argocd.argoproj.io/sync-options"] == "Prune=false,Delete=false"
            assert all("=" not in field for field in annotations)
        if kind == "Service":
            assert obj["spec"].get("type", "ClusterIP") == "ClusterIP"
        if kind == "CronJob":
            spec = obj["spec"]
            assert spec["concurrencyPolicy"] == "Forbid"
            assert spec["timeZone"] == "Europe/London"
            assert spec.get("suspend", False) == (name == "rollback")
            pod = spec["jobTemplate"]["spec"]["template"]["spec"]
            assert not pod["automountServiceAccountToken"]
            if name != "backup":
                assert pod["containers"][0]["args"] == [name]
                assert "driftwatt.local/worker:" in pod["containers"][0]["image"]
            else:
                assert pod["initContainers"][0]["name"] == "backup-registry"
    for job, time in SCHEDULE.items():
        spec = resources["CronJob", job]["spec"]
        hour, minute = map(int, time.split(":"))
        assert spec["schedule"] == f"{minute} {hour} * * *"
    api = resources["Rollout", "api"]["spec"]
    container = api["template"]["spec"]["containers"][0]
    assert "driftwatt.local/api:" in container["image"]
    assert container["env"][0]["valueFrom"]["secretKeyRef"]["key"] == "reader"
    strategy = api["strategy"]["canary"]
    assert ("Service", strategy["canaryService"]) in resources
    for step in strategy["steps"]:
        if "analysis" in step:
            for template in step["analysis"]["templates"]:
                assert ("AnalysisTemplate", template["templateName"]) in resources
    for (kind, _name), obj in resources.items():
        if kind == "Deployment":
            for volume in obj["spec"]["template"]["spec"]["volumes"]:
                if "persistentVolumeClaim" in volume:
                    pvc = volume["persistentVolumeClaim"]["claimName"]
                    assert ("PersistentVolumeClaim", pvc) in resources
                if "configMap" in volume:
                    assert ("ConfigMap", volume["configMap"]["name"]) in resources


def test_workflow_publication_and_alert_configuration():
    workflow = yaml.safe_load(Path(".github/workflows/verify.yml").read_bytes())
    assert "pull_request_target" not in workflow["on"]
    assert workflow["permissions"] == {"contents": "read"}
    assert all("self-hosted" not in v["runs-on"] for v in workflow["jobs"].values())
    assert workflow["on"]["workflow_dispatch"]["inputs"]["publish"]["default"] is False
    jobs = workflow["jobs"]
    for name, job in jobs.items():
        for step in job["steps"]:
            if "uses" in step:
                assert re.fullmatch(r"actions/[a-z-]+@[a-f0-9]{40}", step["uses"])
        if name != "publish":
            assert "write" not in job.get("permissions", {}).values()
            assert all("docker push" not in step.get("run", "") for step in job["steps"])
    publish = jobs["publish"]
    assert publish["needs"] == "verify"
    assert publish["permissions"] == {"contents": "read", "packages": "write"}
    assert publish["if"] == (
        "github.event_name == 'workflow_dispatch' "
        "&& github.ref == 'refs/heads/main' && inputs.publish"
    )
    commands = [step.get("run", "") for step in publish["steps"]]
    assert commands[-2] == "bash scripts/check-images.sh" and "docker push" in commands[-1]
    assert "docker push" not in Path("scripts/check-images.sh").read_text()
    config = Path("deployment/k3s")
    dashboard = json.loads((config / "dashboard.json").read_bytes())
    assert all(p["datasource"]["uid"] == "dw" for p in dashboard["panels"])
    prom = yaml.safe_load((config / "prometheus.yml").read_bytes())
    assert prom["scrape_configs"][0]["honor_labels"]
    rules = yaml.safe_load((config / "rules.yml").read_bytes())
    assert "ForecastOverdue" in [rule["alert"] for rule in rules["groups"][0]["rules"]]
