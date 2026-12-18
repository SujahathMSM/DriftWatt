"""Offline checks for accidental disclosure in the Git index and reachable history."""

import argparse
import re
import subprocess
from pathlib import PurePosixPath

PRIVATE = re.compile(
    r"(^|/)(\.runtime|\.kube|\.ssh|\.aws|\.venv|artifacts|mlruns|\.dvc/cache|data/(raw|processed))/"
    r"|(^|/)(\.env(?!\.example$)(?:\..*)?|kubeconfig(?:\..*)?|id_rsa|id_ed25519|credentials)$"
    r"|\.(pem|key|pfx|p12|tfstate(?:\..*)?|tfvars|dump|sqlite3?|db|pt|pkl|ubj|npz|tar|zip)$",
    re.I,
)
PATTERNS = {
    "private key": rb"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----",
    "access token": rb"gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[\w]{40,}"
    rb"|(?:AKIA|ASIA)[A-Z0-9]{16}|xox[baprs]-[\w-]{12,}",
    "embedded login": rb"(?i)\b(?:https?|postgres(?:ql)?|ssh)://[^\s/:]+:[^\s/@]+@",
    "literal credential": b"(?i)\\b(?:password|api_key|access_token|client_secret)"
    rb"""\s*[:=]\s*['"][a-z0-9+/_.=-]{12,}['"]""",
    "home directory": rb"(?i)(?:[a-z]:[\\/]users[\\/]|/(?:home|Users)/)[^/\s\\]+[\\/]",
    "private host": rb"(?<![\d.])(?:192\.168|10\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01]))"
    rb"\.\d{1,3}\.\d{1,3}(?![\d.])",
}


def git(*args: str) -> bytes:
    return subprocess.check_output(["git", *args])


def findings(path: str, content: bytes) -> list[str]:
    issues = []
    if PRIVATE.search(path) or (path.startswith("data/snapshots/") and not path.endswith(".dvc")):
        issues.append("private file")
    if len(content) > 5_000_000:
        issues.append("oversize file")
    if PurePosixPath(path).suffix == ".png" and content.startswith(b"\x89PNG\r\n\x1a\n"):
        return issues  # Screenshots also require visual inspection.
    if b"\0" in content:
        issues.append("unexpected binary")
    issues.extend(label for label, pattern in PATTERNS.items() if re.search(pattern, content))
    return issues


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--public", action="store_true", help="Require noreply author and committer addresses"
    )
    args = parser.parse_args()
    objects = set()
    commits = git("rev-list", "HEAD").splitlines()
    for rev in commits:
        for row in git("ls-tree", "-r", "-z", rev.decode()).split(b"\0"):
            if row:
                meta, path = row.split(b"\t", 1)
                objects.add((meta.split()[2], path))
    for row in git("ls-files", "--stage", "-z").split(b"\0"):
        if row:
            meta, path = row.split(b"\t", 1)
            objects.add((meta.split()[1], path))
    problems = set()
    for oid, raw in objects:
        name = raw.decode()
        for issue in findings(name, git("cat-file", "blob", oid.decode())):
            problems.add((name, issue))
    for rev in commits:
        message = git("show", "-s", "--format=%B", rev.decode())
        for issue in findings("message", message):
            problems.add((rev[:8].decode(), issue))
    emails = git("log", "--format=%ae%n%ce", "HEAD").splitlines()
    private = all(address.lower().endswith(b"@users.noreply.github.com") for address in emails)
    print(f"Checked {len(commits)} commits and {len(objects)} file versions including the index")
    if not private:
        print("History includes non-noreply metadata. Review before public distribution.")
    for name, issue in sorted(problems):
        print(f"{name!r} - {issue}")
    if problems or (args.public and not private):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
