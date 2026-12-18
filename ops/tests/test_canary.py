"""Check isolation and evidence requirements without claiming controller execution."""

import json
import shlex
import subprocess
import sys

import pytest
import yaml

from scripts import canary_drill


def rendered():
    items = yaml.safe_load_all(subprocess.check_output(["kubectl", "kustomize", "deployment/k3s"]))
    return {item["kind"]: item for item in items}


def test_drill_isolation():
    manifests = rendered()
    live = manifests["Rollout"]
    analysis = manifests["AnalysisTemplate"]
    before = json.dumps([live, analysis])
    name = "dw-drill-test"
    policy, service, preview, test, copy = canary_drill.objects(live, analysis, name)
    assert before == json.dumps([live, analysis])
    assert copy["spec"]["selector"]["matchLabels"] == {"app": name}
    assert copy["spec"]["template"]["metadata"]["labels"] == {"app": name}
    assert service["spec"]["selector"] == preview["spec"]["selector"] == {"app": name}
    assert policy["spec"]["ingress"][0]["from"][0]["podSelector"]["matchLabels"] == {"app": name}
    canary = copy["spec"]["strategy"]["canary"]
    assert canary["canaryService"] == preview["metadata"]["name"]
    assert canary["steps"][1]["analysis"]["templates"][0]["templateName"] == name
    metric = test["spec"]["metrics"][0]
    assert metric["failureCondition"] == analysis["spec"]["metrics"][0]["successCondition"]
    assert f"{name}-preview." in metric["provider"]["web"]["url"]


@pytest.mark.parametrize("status", ["Failed", "Error"])
@pytest.mark.parametrize("via_ssh", [False, True])
def test_drill_requires_failed_measurement(monkeypatch, status, via_ssh):
    source = rendered()
    applied = []
    deleted = []
    patches = []

    def fake(command, input, timeout):
        nonlocal applied
        if via_ssh:
            assert command[0] == "ssh" and "StrictHostKeyChecking=yes" in command
            assert "BatchMode=yes" in command and "HostKeyAlias=known-host" in command
            assert command[-2] == "operator@home"
            inner = shlex.split(command[-1])
            assert inner[:4] == ["docker", "exec", "-i", "driftwatt-k3s"]
            command = inner[4:]
        assert command[:3] == ["kubectl", "--context", "mock"]
        args = command[6:]
        if args[0] == "create":
            applied.append(json.loads(input))
            return b"created"
        if args[0] == "delete":
            deleted.append(args[2])
            return b"deleted"
        if args[0] == "patch":
            patches.append(json.loads(args[-1]))
            return b"patched"
        if args[1] == "--raw":
            return b'{"status":"ready"}'
        if args[1] == "analysistemplates.argoproj.io":
            return json.dumps(source["AnalysisTemplate"]).encode()
        if args[1] == "rollouts.argoproj.io":
            rejected = args[2] != "api" and len(patches) == 1
            state = {
                "phase": "Degraded" if rejected else "Healthy",
                "abort": rejected,
                "stableRS": "original",
            }
            return json.dumps({**source["Rollout"], "status": state}).encode()
        if args[1] == "pods":
            pod = {
                "metadata": {"labels": {"rollouts-pod-template-hash": "original"}},
                "status": {"conditions": [{"type": "Ready", "status": "True"}]},
            }
            return json.dumps({"items": [pod] * 4}).encode()
        assert args[1] == "analysisruns.argoproj.io"
        run = {
            "metadata": {
                "ownerReferences": [{"kind": "Rollout", "name": applied[-1]["metadata"]["name"]}],
                "name": "mock",
            },
            "status": {
                "phase": status,
                "metricResults": [{"measurements": [{"phase": status, "value": "ready"}]}],
            },
        }
        return json.dumps({"items": [run]}).encode()

    argv = ["canary_drill.py", "--context", "mock"]
    if via_ssh:
        argv.extend(["--ssh-docker", "operator@home", "--host-key-alias", "known-host"])
    monkeypatch.setattr(sys, "argv", argv)
    monkeypatch.setattr(subprocess, "check_output", fake)
    if status == "Error":
        with pytest.raises(RuntimeError, match="No confirmed"):
            canary_drill.main()
    else:
        canary_drill.main()
        assert patches[1][0]["value"] == applied[-1]["spec"]["template"]
    assert len(applied) == 5
    assert deleted == [o["metadata"]["name"] for o in reversed(applied)]
