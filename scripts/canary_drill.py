"""Exercise Argo's real abort path on an isolated copy of the deployed API."""

import argparse
import copy
import json
import re
import shlex
import subprocess
import time
import uuid
from typing import Any

NS = "driftwatt"
Object = dict[str, Any]


def objects(rollout: Object, analysis: Object, name: str) -> list[Object]:
    """Use distinct selectors, traffic and analysis. Reuse only the read-only API role."""
    spec = copy.deepcopy(rollout["spec"])
    spec["selector"] = {"matchLabels": {"app": name}}
    spec["template"]["metadata"] = {"labels": {"app": name}}
    canary = spec["strategy"]["canary"]
    canary["canaryService"] = name + "-preview"
    canary["steps"] = [
        {"setWeight": 25},
        {"analysis": {"templates": [{"templateName": name}]}},
    ]
    test = copy.deepcopy(analysis["spec"])
    metric = test["metrics"][0]
    metric["provider"]["web"]["url"] = f"http://{name}-preview.{NS}.svc:8000/readyz"
    # A successful response proves the preview was reachable and deliberately fails this gate.
    metric["failureCondition"] = metric.pop("successCondition")
    metric["successCondition"] = 'result == "deliberately-unreachable-state"'
    metric["count"] = 1
    metric["failureLimit"] = 0
    labels = {"driftwatt-drill": name}

    def resource(api: str, kind: str, body: Object, suffix: str = "") -> Object:
        return {
            "apiVersion": api,
            "kind": kind,
            "metadata": {"name": name + suffix, "namespace": NS, "labels": labels},
            "spec": body,
        }

    service = {"selector": {"app": name}, "ports": [{"port": 8000}]}
    return [
        resource(
            "networking.k8s.io/v1",
            "NetworkPolicy",
            {
                "podSelector": {"matchLabels": {"app": "postgres"}},
                "policyTypes": ["Ingress"],
                "ingress": [
                    {
                        "from": [{"podSelector": {"matchLabels": {"app": name}}}],
                        "ports": [{"protocol": "TCP", "port": 5432}],
                    }
                ],
            },
        ),
        resource("v1", "Service", service),
        resource("v1", "Service", service, "-preview"),
        resource("argoproj.io/v1alpha1", "AnalysisTemplate", test),
        resource("argoproj.io/v1alpha1", "Rollout", spec),
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--context", required=True, help="Exact kubectl context for the drill")
    parser.add_argument("--ssh-docker", help="Trusted SSH destination running driftwatt-k3s")
    parser.add_argument("--host-key-alias", help="Existing SSH known_hosts identity")
    parser.add_argument(
        "--candidate-image", help="Optional verified GHCR API image pinned by digest"
    )
    options = parser.parse_args()
    if options.candidate_image is not None and not re.fullmatch(
        r"ghcr\.io/sujahathmsm/driftwatt-api@sha256:[0-9a-f]{64}", options.candidate_image
    ):
        parser.error("Use a full DriftWatt API digest from the verified release")
    context = options.context
    command = ["kubectl", "--context", context, "-n", NS, "--request-timeout=15s"]
    name = "dw-drill-" + uuid.uuid4().hex[:8]

    def execute(*args: str, body: Object | None = None) -> str:
        invocation = command + list(args)
        if options.ssh_docker:
            ssh = ["ssh", "-4", "-o", "StrictHostKeyChecking=yes", "-o", "BatchMode=yes"]
            if options.host_key_alias:
                ssh.extend(["-o", "HostKeyAlias=" + options.host_key_alias])
            invocation = [
                *ssh,
                "--",
                options.ssh_docker,
                shlex.join(["docker", "exec", "-i", "driftwatt-k3s", *invocation]),
            ]
        return subprocess.check_output(
            invocation,
            input=b"" if body is None else json.dumps(body).encode(),
            timeout=45,
        ).decode()

    def get(*args: str) -> Object:
        return dict(json.loads(execute("get", *args, "-o", "json")))

    live = get("rollouts.argoproj.io", "api")
    if live["status"]["phase"] != "Healthy":
        raise RuntimeError("Live rollout must already be healthy")
    template = get("analysistemplates.argoproj.io", "check-preview")
    resources = objects(live, template, name)
    draft = resources[-1]
    stable_template = draft["spec"]["template"]
    expected = draft["spec"]["replicas"]
    selector = f"app={name}"
    path = f"/api/v1/namespaces/{NS}/services/http:{name}:8000/proxy/readyz"

    def ready() -> None:
        if json.loads(execute("get", "--raw", path)).get("status") != "ready":
            raise RuntimeError("Readiness probe failed")

    def wait_for(phase: str, stable: str = "") -> Object:
        deadline = time.monotonic() + 300
        while time.monotonic() < deadline:
            result = get("rollouts.argoproj.io", name)
            state = result.get("status", {})
            if phase == state.get("phase") and state.get("stableRS"):
                if stable and stable != state["stableRS"]:
                    raise RuntimeError("The failed canary replaced the stable revision")
                pods = get("pods", "-l", selector)["items"]
                hashes = [
                    pod["metadata"]["labels"].get("rollouts-pod-template-hash")
                    for pod in pods
                    if not pod["metadata"].get("deletionTimestamp")
                    and any(
                        condition["type"] == "Ready" and condition["status"] == "True"
                        for condition in pod.get("status", {}).get("conditions", [])
                    )
                ]
                if hashes == [state["stableRS"]] * expected:
                    ready()
                    return state
            time.sleep(3)
        raise TimeoutError(f"{name} never reached {phase} with {expected} ready stable pods")

    created = []
    print("Drill", context, name, flush=True)
    try:
        for obj in resources:
            execute("create", "-f", "-", body=obj)
            created.append(obj)
        initial = wait_for("Healthy")
        stable = initial["stableRS"]
        print("Stable", stable, flush=True)
        candidate = copy.deepcopy(stable_template)
        if options.candidate_image:
            (api,) = [c for c in candidate["spec"]["containers"] if c["name"] == "api"]
            api.update(image=options.candidate_image, imagePullPolicy="IfNotPresent")
            print("Candidate", api["image"], flush=True)
        candidate["metadata"]["annotations"] = {"driftwatt.invalid/probe": "reject"}
        execute(
            "patch",
            "rollouts.argoproj.io",
            name,
            "--type=json",
            "-p",
            json.dumps([{"op": "replace", "path": "/spec/template", "value": candidate}]),
        )
        failed = wait_for("Degraded", stable)
        runs = get("analysisruns.argoproj.io")["items"]
        evidence = [
            run
            for run in runs
            if any(
                owner["name"] == name and owner["kind"] == "Rollout"
                for owner in run["metadata"].get("ownerReferences", [])
            )
            and run.get("status", {}).get("phase") == "Failed"
            and any(
                m["phase"] == "Failed" and m.get("value") in ("ready", '"ready"')
                for metric in run["status"].get("metricResults", [])
                if metric.get("name") == "database-readiness"
                for m in metric.get("measurements", [])
            )
        ]
        if not failed.get("abort") or not evidence:
            raise RuntimeError("No confirmed controller abort on the intended probe")
        print("Rejected", evidence[0]["metadata"]["name"], "stable pods", expected, flush=True)
        execute(
            "patch",
            "rollouts.argoproj.io",
            name,
            "--type=json",
            "-p",
            json.dumps([{"op": "replace", "path": "/spec/template", "value": stable_template}]),
        )
        wait_for("Healthy", stable)
        current = get("rollouts.argoproj.io", "api")
        if (
            current["status"]["phase"] != "Healthy"
            or current["status"]["stableRS"] != live["status"]["stableRS"]
        ):
            raise RuntimeError("Live API revision changed during the drill")
        print("Rollback verified", stable, "live API unchanged")
    finally:
        for obj in reversed(created):
            execute(
                "delete",
                obj["kind"].lower(),
                obj["metadata"]["name"],
                "--ignore-not-found=true",
                "--wait=false",
            )


if __name__ == "__main__":
    main()
