"""Replay Batch Transform's HTTP contract in an isolated container with the real model."""

import json
import math
import subprocess
import tarfile
import tempfile
from pathlib import Path

ROOT = Path(".runtime/cloud").resolve()
IMAGE = "driftwatt-cloud:local"
CLIENT = """
import time, sys, json
from urllib import request, error
base = 'http://127.0.0.1:8080'
for i in range(100):
    try:
        assert request.urlopen(base+'/ping', timeout=2).read()==b'ok'
        break
    except error.URLError:
        time.sleep(0.1)
else:
    raise RuntimeError('No ping')
def send(data, mime='text/csv'):
    req=request.Request(base+'/invocations', data, {'Content-Type':mime})
    return request.urlopen(req, timeout=10).read().decode()
for data, mime, status in [(b'0,1','text/csv',400),(b'0','text/plain',415),
                           (b'nan,'*18+b'1','text/csv',400)]:
    try:
        send(data,mime)
    except error.HTTPError as exc:
        assert exc.code==status
    else:
        raise RuntimeError('Accepted invalid input')
lines=sys.stdin.buffer.read().splitlines()
full=send(b'\\n'.join(lines)).splitlines()
assert full==[send(line) for line in lines]
print(json.dumps(full))
"""


def docker(*args, data=None):
    return subprocess.check_output(["docker", *args], input=data, timeout=60).decode().strip()


def main():
    name = (ROOT / "latest.txt").read_text(encoding="ascii")
    run = (ROOT / name / "ml").resolve()
    if not run.is_relative_to(ROOT) or not name.startswith("run-"):
        raise ValueError("Unexpected run directory")
    (model,) = (run / "models").glob("*/output/model.tar.gz")
    rows = (run / "batch/rows.csv").read_bytes()
    with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
        with tarfile.open(model) as tar:
            tar.extractall(tmp, filter="data")
        container = docker(
            "run",
            "-d",
            "--rm",
            "--network",
            "none",
            "--read-only",
            "-v",
            f"{tmp}:/opt/ml/model:ro",
            IMAGE,
            "serve",
        )
        try:
            values = json.loads(docker("exec", "-i", container, "python", "-c", CLIENT, data=rows))
        finally:
            docker("stop", "--time", "2", container)
    forecasts = list(map(float, values))
    if len(forecasts) != 48 or not all(math.isfinite(v) and v > 0 for v in forecasts):
        raise ValueError("Batch predictions are missing or invalid")
    (run / "predictions.csv").write_text("\n".join(values) + "\n", encoding="ascii")
    print("48 predictions match individual requests, MW range", min(forecasts), max(forecasts))


if __name__ == "__main__":
    main()
