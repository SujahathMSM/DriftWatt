# DriftWatt operations

## Operate the private Ubuntu cluster

The single-node k3s deployment took over on 18 December 2026. Run these checks from a trusted shell on Ubuntu. Docker access controls the entire node. No host ports are published. Keep the kubeconfig and service credentials inside the cluster.

```bash
docker inspect driftwatt-k3s --format '{{.State.Status}} {{.HostConfig.RestartPolicy.Name}}'
docker exec driftwatt-k3s kubectl get nodes
docker exec driftwatt-k3s kubectl -n driftwatt get rollout,pods,pvc,cronjobs,jobs
docker exec driftwatt-k3s kubectl -n driftwatt get --raw /api/v1/namespaces/driftwatt/services/http:api:8000/proxy/readyz
docker exec driftwatt-k3s kubectl -n driftwatt get --raw /api/v1/namespaces/driftwatt/services/http:api:8000/proxy/v1/forecasts/2026-12-19
```

Expect a Ready node, a Healthy API with four available replicas, five Bound claims, seven enabled jobs and a suspended rollback. Change the final path to `/v1/scores/2026-12-19` after 00:45 London on 20 December. A missing score before then is expected. Keep the old Windows publisher stopped. The cluster has its own database and registry, and no automatic stop date.

For recovery, restart the existing `driftwatt-k3s` container if stopped. It runs with `unless-stopped` on `driftwatt-net`. The named volume `driftwatt-k3s-data` holds k3s state under `/var/lib/rancher/k3s`, including all five claims under `storage/`. Preserve the container, volumes and release archives. Before rebuilding, back up the data, server token and configuration securely. The resolver drop-in `/etc/rancher/k3s/config.yaml.d/30-driftwatt-dns.yaml` points to `/var/lib/rancher/k3s/dw-resolv.conf` with reachable upstream resolvers. Reapply this setting on replacement and check DNS before starting jobs. Treat this privileged Docker container as host-level access.

To repeat the isolated canary drill from a client with an authorized SSH key, set `DEST` to the trusted SSH destination and `IDENTITY` to the verified known_hosts name. Omit the alias option when they use the same host name. The drill uses the container's default context.

```bash
python3 scripts/canary_drill.py --context default --ssh-docker "$DEST" --host-key-alias "$IDENTITY"
```

For a cross-image rehearsal, append `--candidate-image "ghcr.io/sujahathmsm/driftwatt-api@$API_DIGEST"` using a reviewed SHA-256 digest. Only the isolated second revision changes. The script requires a failed readiness measurement and controller abort, then checks four ready stable replicas, service readiness and the unchanged live revision. A transport error or an unexpected value fails the drill. For a live incident, follow the Git rollback procedure below.

## Windows trial (stopped)

The trial is private to the laptop. It uses an isolated PostgreSQL 18 data directory in `.runtime/postgres` on 127.0.0.1 port 18543. A PowerShell parent owns the database. A Python supervisor starts the API, monitoring and one-shot jobs. The process has no login or reboot hook. The original 32-day expiry in `.runtime/run.json` survives a restart.

| Local service | Check |
| --- | --- |
| [FastAPI](http://127.0.0.1:18761/docs) | [Readiness](http://127.0.0.1:18761/readyz) checks PostgreSQL. Liveness only checks the process. |
| [Grafana](http://127.0.0.1:13000/d/driftwatt) | Sign in as `admin`. Run `.\scripts\dashboard-login.ps1` in a private PowerShell 7 session to display the local password. Do not share its output. |
| [Prometheus](http://127.0.0.1:19090/alerts) | Check alert state and [scrape health](http://127.0.0.1:19090/targets). Rules are local. No external notification destination is configured. |

Run the following from the repository root. The first command uses read-only database permissions. The second verifies backups in a separate, temporary database and issues 120 local HTTP requests.

```powershell
.\scripts\trial.ps1
pwsh -NoProfile -File .\scripts\check-local.ps1
```

Count at least 30 consecutive scored target dates. Also inspect the timestamp window, coverage, failures, oldest and newest targets and alert history. A long streak alone cannot prove continuous availability. A missed cutoff cannot be recreated with later receipts. Sleep, logoff, shutdown and connectivity loss can cause gaps.

### Stop or resume

Create the stop marker once, then wait for the currently running job to finish and `.runtime/supervisor.pid` to disappear. The parent shuts down its own PostgreSQL instance.

```powershell
New-Item -ItemType File -Path .runtime/stop
```

Before switching back, suspend the cluster schedules, wait for active jobs to finish and reconcile the data and release state. To resume before expiry, use a dedicated PowerShell 7 process. Remove the stop marker only if intentionally resuming. Do not start a second copy. On a fresh checkout install PostgreSQL 18 and kubectl separately. The monitoring script verifies the Windows [Prometheus release](https://github.com/prometheus/prometheus/releases/tag/v3.17.0) and [Grafana release](https://grafana.com/grafana/download/13.4.0?edition=oss&platform=windows) against pinned hashes.

```powershell
uv sync --project ops --locked
.\scripts\monitoring.ps1
if (Test-Path .runtime/stop) { Remove-Item -LiteralPath .runtime/stop }
pwsh -NoProfile -File .\scripts\local-run.ps1
```

Local credentials are sealed with Windows DPAPI. Preserve the original Windows account and protect the data directory and backups. Check `.runtime/pg.log`, `.runtime/prometheus.log`, `.runtime/grafana.log` and the launcher logs. A clean restart of an existing database must reuse its matching credential. A fresh checkout starts empty and needs the research artifacts below to reproduce the historical registry.

## Schedule and failure handling

| Europe/London | Action | Evidence |
| --- | --- | --- |
| 00:45 | Score completed days, prioritizing unscored forecasts, up to seven targets per pass | MAE, RMSE, MAPE and bias. NDF and local scores on the same matched slots. Transport failure leaves the benchmark pending. |
| 02:15 | Compare the latest seven days against the preceding seven | Persist an Evidently drift report, calibrated quantile distance and period-weighted MAE after 14 complete days. |
| 03:15 | Evaluate retraining trigger | First of month, elevated error or feature drift. No model change without a passing gate. |
| 04:30 | Back up both stores | PostgreSQL custom dump and SQLite online copy with immutable MLflow artifacts. |
| 07:45 | Ingest lagged INDO and holidays | D−1 and target−7 observations, with delivery timestamps. |
| 08:00 | Capture all six cities | Only previous_day2 temperature. Excluded from both model paths until a comparable training history exists. |
| 09:00 | Forecast the next market day | One immutable forecast with 46, 48 or 50 UTC slots. Late inputs fail the cutoff checks. |

Cluster CronJobs forbid concurrent runs of the same job and have a 30-minute start deadline. Scheduled jobs have a 30-minute execution deadline and a backoff limit of three. Inspect job history after outages. The optional Windows supervisor checks every 15 seconds and retries after 15 minutes during the same day. PostgreSQL locks prevent overlapping runs of one job. Unscored days can be retried. The score endpoint returns 404 until results exist. Forecasts are never regenerated to improve a past score.

## Lineage and promotion

The root lock and frozen source are research evidence. The separate `ops/uv.lock` covers the new runtime. DVC tracks the local snapshot directory via `data/snapshots/phase3.dvc`. No DVC remote is configured. Keep a separate protected copy of the cache, snapshots, generated reports and `artifacts/phase3`. Git alone cannot restore them.

With that evidence present, verify the pointer, log the three historical models and inspect [MLflow](http://127.0.0.1:15000) on demand.

```powershell
uv run --project ops --locked dvc status
uv run --project ops --locked python -m driftwatt.operations.registry
uv run --project ops --locked mlflow server --host 127.0.0.1 --port 15000 --backend-store-uri sqlite:///artifacts/registry/tracking.db
```

Research versions are blocked from serving. PyTorch is quarantined after the repeated-hour failure. Weekly persistence starts live. The constrained challenger is XGBoost with the validation parameters. The final historical test has already been inspected and cannot certify this decision. Fresh data is required.

The trigger cutoffs in `ops/policy.json` use the 95th percentiles from four development windows. These are provisional, particularly drift with four week pairs. The trigger uses 101 quantile displacements normalized by reference standard deviation. Evidently's Wasserstein report provides a separate diagnostic.

| Check | Threshold or rule |
| --- | --- |
| Seven-day MAE | Weekly above 2,478.87 MW or XGBoost above 2,823.91 MW |
| Drift of weekly lag | Above 0.43149 |
| Challenger | Minimum 14 days of training, one purged day, then 14 common future evaluation days. Require complete coverage and no overlap with incumbent training. |
| Promotion | MAE improvement at least 3.3502% rounded, one quarter of development gain with a 1% floor. Absolute bias at most 1,675.58 MW. |
| Runtime | Warm prediction p95 at most 1,000 ms over 20 batches of up to 50 rows. This engineering limit excludes artifact retrieval. |
| Safety | Finite positive values, correct grids, clock flag perturbation check, checksums and identical reloaded predictions. |

Each evaluated candidate gets parameters, metrics, a snapshot manifest, a source hash and the base Git revision. Uncommitted edits do not have their own Git SHA. The PostgreSQL release table controls the next forecast. A registry entry alone cannot activate a model. Investigate orphan runs after any database failure between registration and release.

**One-command model rollback** restores the prior release for future jobs. A second immediate rollback is refused. Test only with a promoted model.

```powershell
.\scripts\trial.ps1 -Action rollback
```

The equivalent cluster command uses a suspended CronJob template.

```bash
kubectl -n driftwatt create job --from=cronjob/rollback rollback-$(date +%s)
```

## GitOps release procedure

The single-node deployment uses [Argo CD Core](https://argo-cd.readthedocs.io/en/stable/operator-manual/installation/) and Argo Rollouts. There is no public webhook, dashboard port or self-hosted CI runner. The following snippets assume an authorized cluster context. For the containerized node use `docker exec -i driftwatt-k3s kubectl` and pipe local manifests through stdin to `-f -`. Use the release checkout to render Kustomize before sending it to the node.

The MLflow deployment provides tracking, artifact storage and the model registry. Kubernetes CronJobs run training. Keep MLFLOW_SERVER_ENABLE_JOB_EXECUTION set to false to avoid allocating unused background workers inside the 2 GiB registry container. Run worker smoke tests in a disposable pod with the worker job limits. After a registry change, check readiness, restart count and memory usage. Use disposable storage for write tests.

For a fresh installation of Core, verify the context, download the exact manifest used in the rehearsal and inspect its permissions. The checksum is for [v3.6.7](https://github.com/argoproj/argo-cd/releases/tag/v3.6.7). Reassess compatibility and security before upgrading. Never apply a floating installation URL.

```bash
set -eu
kubectl config current-context
mkdir -p .runtime
cd .runtime
curl -fsSL https://raw.githubusercontent.com/argoproj/argo-cd/803c55c4f03d8800ec228b9c24dd302c23df2ec1/manifests/core-install.yaml -o core-v3.6.7.yaml
echo '4ef58c3726ada9932de025ac6891cf473e2aefacfbf4d70b63a44f287947094f  core-v3.6.7.yaml' | sha256sum -c -
kubectl create namespace argocd
kubectl -n argocd apply --server-side --dry-run=server -f core-v3.6.7.yaml
kubectl -n argocd apply --server-side -f core-v3.6.7.yaml
kubectl -n argocd rollout status statefulset/argocd-application-controller --timeout=600s
cd ..
```

1. Follow the [manual release procedure](release.md). Use the generated digest overlay and application. The private base is for imported images. The release generator never applies resources.
2. Confirm the intended context. For a **new cluster only**, create the namespace and its credentials once. The bootstrap sends the secret through stdin and refuses to overwrite it. Back it up securely outside Git.

   ```bash
   kubectl config current-context
   kubectl create namespace driftwatt
   python3 scripts/cluster-secret.py
   ```

3. Keep existing credentials, claims and the single scheduler. Compare volume identities and save a verified backup before release. The project restricts the source repository, namespace and resource kinds. The checked-in Application enables self-healing and disables pruning. Initially omit its automated policy to allow inspection. Never submit a dry run that replaces an immutable completed Job. The Sync hook creates a fresh initialization job and reuses the existing roles.

   ```bash
   kubectl config current-context
   kubectl apply -f deployment/project.yaml
   uv run --project ops --locked python -c 'import yaml; a=yaml.safe_load(open("deployment/application.yaml")); a["spec"]["syncPolicy"].pop("automated", None); print(yaml.safe_dump(a))' | kubectl apply -f -
   kubectl -n argocd get application driftwatt
   kubectl -n driftwatt get pods,pvc,cronjobs,rollouts,analysisruns
   ```

   Verify the Git revision, actual diff and image availability. Request a manual sync of the reviewed revision in the authorized context. Wait for the operation to succeed, check both readiness analyses and verify the forecast data before applying the checked-in automated policy.

   ```bash
   kubectl -n argocd patch application driftwatt --type merge -p "{\"operation\":{\"sync\":{\"revision\":\"$REVIEWED_SHA\",\"prune\":false}}}"
   kubectl -n argocd get application driftwatt -w
   # Stop watching after checking the exact revision, Synced, Healthy and Succeeded.
   kubectl apply -f deployment/application.yaml
   ```

4. Verify the first release, then change the API image on a subsequent release. Four replicas approximate 25% and 50% canary weights. The regular Service includes both revisions. The preview Service selects the new revision. Two [web analyses](https://argo-rollouts.readthedocs.io/en/stable/analysis/web/) each require five ready responses, with a two-minute pause between stages. These probes test service readiness. Model quality is handled independently.
5. Once the API rollout is Healthy, confirm the intended context and run the isolated controller drill. It needs room for four additional API pods plus one surge pod and permission to use the Service proxy.

   ```bash
   kubectl config current-context
   python3 scripts/canary_drill.py --context <verified-context>
   ```

   The drill creates a separate Rollout, two Services, an AnalysisTemplate and a narrowly scoped PostgreSQL policy in the DriftWatt namespace. A pod annotation creates a second revision. An intentionally inverted preview check rejects a valid readiness response at 25%. The script requires a failed measurement, controller abort, the original ready replicas and a working Service. It then restores the original template, verifies the live API revision and removes the drill resources. A timeout or transport error fails the drill. Capture the actual analysis name and stable hash before claiming success.

6. For a real release incident, revert the desired Git image to the last known good version before resuming auto-sync. For an emergency undo with reconciliation paused and the Argo Rollouts CLI installed, use `kubectl argo rollouts undo api -n driftwatt`.

Cluster diagnostics use `kubectl -n driftwatt port-forward svc/api 18761:8000` or `kubectl -n driftwatt port-forward svc/grafana 13000:3000`. Check CronJob history separately for backup failures. Cluster backups use a separate PVC on the same node. Copy verified backups off-host, monitor free space and define retention before prolonged use. A lost node can otherwise destroy both primary and backup data.

## Offline fallback with preloaded images

For a staging node without published API or worker images, use the local renderer below. It leaves the GitOps configuration untouched. Use a new namespace on the intended single-node k3s cluster with Argo Rollouts installed. Keep Argo CD reconciliation for this application disabled until its repository and release images exist. PostgreSQL, Prometheus and Grafana images still require registry access or separate imports.

From the project root in a Linux shell on the intended build host, set `TAG` to the first 16 hex characters of the build input archive's SHA-256 and `REVISION` to its base Git SHA. Transfer the resulting image archive privately to the k3s node if it runs on another machine.

```bash
docker build --target api -t "driftwatt.local/api:$TAG" .
docker build --target worker --build-arg REVISION="$REVISION" -t "driftwatt.local/worker:$TAG" .
docker save -o driftwatt-images.tar "driftwatt.local/api:$TAG" "driftwatt.local/worker:$TAG"
docker exec -i driftwatt-k3s ctr -n k8s.io images import - < driftwatt-images.tar
```

If worker export fails a CRC check, discard the failed export. See the [repacking procedure](#worker-export-recovery) below. After confirming the kubectl context, create the namespace and its credentials once as above. Use the operations environment to render a local release. The initial command suspends every CronJob to prevent duplicate runs during verification. The commands below assume a configured kubectl client. For a container-only context, pipe manifests to `docker exec -i driftwatt-k3s kubectl apply -f -` on the host, using `--dry-run=server` first. Wait for the stores to be ready before initializing the schema and enabling the API and workers.

```bash
mkdir -p .runtime
uv run --project ops --locked python scripts/render_k3s.py "$TAG" > .runtime/staging.yaml
kubectl apply --dry-run=server -f .runtime/staging.yaml
kubectl apply -f .runtime/staging.yaml
kubectl -n driftwatt wait --for=condition=complete job/init-store --timeout=300s
kubectl -n driftwatt get rollout api
python3 scripts/canary_drill.py --context <verified-context>
```

When the smoke tests and rollback drill succeed, plan a single cutover from the Windows scheduler. Re-render with `--start-jobs` and apply only after the old scheduler has stopped. The rollback CronJob always stays suspended. Save the build digest, observed rollout status, analysis ID, recovered stable revision and actual timestamps with the release record.

### Worker export recovery

The first Ubuntu release encountered a compressed layer checksum failure. The following fallback copies the locked environment into a fresh image stage and exports uncompressed OCI content. Use a private build directory on the Linux host with Python 3.11+ and space for the archive. Keep the API import separate. Verify each blob before loading, then smoke test with networking disabled. Investigate repeated failures before deploying another release.

```bash
set -eu
umask 077
image="driftwatt.local/worker:$TAG"
cp Dockerfile Dockerfile.release
cat >>Dockerfile.release <<'EOF'

FROM base AS release
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/*
COPY --from=worker /app/ops/.venv /app/ops/.venv
COPY --from=worker /app/src /app/src
COPY --from=worker /app/ops/policy.json /app/ops/policy.json
ARG REVISION
ENV DRIFTWATT_COMMIT=$REVISION
USER 10001:10001
ENTRYPOINT ["python","-m","driftwatt.operations.jobs"]
EOF
docker buildx build -f Dockerfile.release --target release -t "$image" \
  --build-arg REVISION="$REVISION" \
  --output type=oci,dest=worker-uncompressed.tar,compression=uncompressed,force-compression=true,tar=true .
python3 - <<'PY'
import hashlib, tarfile
with tarfile.open("worker-uncompressed.tar") as archive:
    blobs = [m for m in archive if m.isfile() and m.name.startswith("blobs/sha256/")]
    if not blobs:
        raise SystemExit("No OCI blobs")
    for entry in blobs:
        with archive.extractfile(entry) as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != entry.name.split("/")[-1]:
                raise SystemExit(f"Bad digest for {entry.name}")
PY
docker load -i worker-uncompressed.tar
docker run --network none --rm "$image" --help
docker exec -i driftwatt-k3s ctr -n k8s.io images import - <worker-uncompressed.tar
```

## Recovery drill

Restore PostgreSQL with `pg_restore -e -d <empty-test-database> <dump>` in a separate instance with the original roles already created. Check grants, row counts, latest cutoff, release and score coverage. Restore the matching MLflow database and files under the original artifact root while the service is stopped. Verify SQLite integrity, each active checksum and model loading before switching any DSN. The local drill compares every copied artifact and restores the PostgreSQL schema in isolation. A full off-host recovery has not been tested.
