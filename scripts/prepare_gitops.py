"""Prepare a reviewed GHCR overlay and Argo CD application without contacting a cluster."""

import argparse
import re
from pathlib import Path

import yaml

DEPLOYMENT = Path(__file__).resolve().parents[1] / "deployment"


def prepare(
    repository: str, api: str, worker: str, root: Path = DEPLOYMENT, *, automated: bool = False
) -> None:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9_][A-Za-z0-9_.-]*", repository):
        raise ValueError("Use the GitHub owner/repository name")
    images = []
    for name, digest in (("api", api), ("worker", worker)):
        if not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
            raise ValueError(f"Expected the published {name} digest")
        images.append(
            {
                "name": f"driftwatt.local/{name}",
                "newName": f"ghcr.io/{repository.lower()}-{name}",
                "digest": digest,
            }
        )
    if api == worker:
        raise ValueError("Expected distinct API and worker images")
    overlay = {
        "apiVersion": "kustomize.config.k8s.io/v1beta1",
        "kind": "Kustomization",
        "resources": ["../k3s"],
        "images": images,
    }
    app = yaml.safe_load((root / "application.template.yaml").read_bytes())
    app["spec"]["source"]["repoURL"] = f"https://github.com/{repository}.git"
    if automated:
        app["spec"]["syncPolicy"]["automated"] = {"prune": False, "selfHeal": True}
    directory = root / "release"
    directory.mkdir(exist_ok=True)
    for path, obj in (
        (directory / "kustomization.yaml", overlay),
        (root / "application.yaml", app),
    ):
        path.write_text(yaml.safe_dump(obj, sort_keys=False), encoding="utf8", newline="\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repository", help="GitHub owner/repository")
    parser.add_argument("--api", required=True)
    parser.add_argument("--worker", required=True)
    parser.add_argument(
        "--automated", action="store_true", help="Enable reconciliation after manual verification"
    )
    args = parser.parse_args()
    prepare(args.repository, args.api, args.worker, automated=args.automated)
    print("Review deployment/application.yaml and deployment/release before committing.")
