#!/usr/bin/env bash
set -euo pipefail

revision="${GITHUB_SHA:-$(git rev-parse HEAD)}"
[[ "$revision" =~ ^[0-9a-f]{40}$ ]] || exit 2
for target in api worker; do
  docker build --target "$target" --build-arg REVISION="$revision" \
    -t "driftwatt-$target:ci-$revision" .
done
docker run --rm --network none "driftwatt-worker:ci-$revision" --help
api=$(docker run --rm -d --read-only -p 127.0.0.1::8000 "driftwatt-api:ci-$revision")
trap 'docker rm -f "$api" >/dev/null' EXIT
address=$(docker port "$api" 8000/tcp)
[[ "$address" =~ ^127\.0\.0\.1:[0-9]+$ ]] || exit 3
curl -fsS --max-time 5 --retry 15 --retry-delay 1 --retry-max-time 30 \
  --retry-all-errors "http://$address/healthz"
