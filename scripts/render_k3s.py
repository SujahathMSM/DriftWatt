"""Render the private single-node deployment for two images imported into k3s."""

import argparse
import re
import subprocess
import sys
from pathlib import Path

import yaml


def render(tag: str, *, start_jobs: bool = False) -> str:
    if not re.fullmatch("[0-9a-f]{12,64}", tag):
        raise ValueError("Pin a local immutable build tag")
    root = Path(__file__).resolve().parents[1]
    raw = subprocess.check_output(["kubectl", "kustomize", str(root / "deployment/k3s")])
    manifests = list(yaml.safe_load_all(raw))
    found = set()
    for obj in manifests:
        if obj["metadata"].get("namespace") != "driftwatt":
            raise ValueError("Unexpected deployment namespace")
        kind = obj["kind"]
        if kind not in ("Rollout", "Deployment", "Job", "CronJob"):
            continue
        spec = obj["spec"]
        if kind == "CronJob":
            spec["suspend"] = not start_jobs or obj["metadata"]["name"] == "rollback"
            spec = spec["jobTemplate"]["spec"]
        pod = spec["template"]["spec"]
        for container in pod["containers"] + pod.get("initContainers", []):
            for target in ("api", "worker"):
                if container["image"].startswith(f"driftwatt.local/{target}:"):
                    container["image"] = f"driftwatt.local/{target}:{tag}"
                    container["imagePullPolicy"] = "Never"
                    found.add(target)
    output = yaml.safe_dump_all(manifests, sort_keys=False)
    if found != {"api", "worker"}:
        raise ValueError("Missing private image references")
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tag", help="Content fingerprint used for both locally built images")
    parser.add_argument("--start-jobs", action="store_true", help="After cutting over from Windows")
    args = parser.parse_args()
    sys.stdout.buffer.write(render(args.tag, start_jobs=args.start_jobs).encode())
