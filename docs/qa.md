# DriftWatt QA report

**18 December 2026 · Windows regression suite and private Ubuntu k3s deployment**

The private deployment passed the controller rollback drill. Docker Desktop recovered separately on Windows, with all five original containers verified. Hosted CI and GHCR publication passed. A 30-day live record is pending. No cloud training resources or external alert destination were configured.

## Release checks

An independent local clone installed both locked environments from the package cache. The starting checkout had no source captures, fitted weights or database. The [reproduction guide](reproduction.md) lists the commands. The deployment measurements below predate the release tests.

| Check | Observed result |
| --- | --- |
| Clean checkout with PostgreSQL 18 | 83 tests passed, no skips. The disposable database shut down cleanly. |
| Without a database | 76 fixture tests passed. Seven database tests were explicitly deselected. The narrower research command passed 59 with its database test skipped. |
| Static checks | Ruff lint and formatting passed on 63 files. Strict mypy passed on 29 source modules. Internal documentation links resolved. |
| Release controls | Tested the manual publication condition, pinned actions, rejection of invalid release inputs and Kustomize generation. The GHCR overlay replaced one API and ten worker references while preserving the private base. Bash syntax checks passed. |
| Recovery and research | All 200 DVC-restored files matched SHA-256. The separate original-workspace audit verified frozen inputs, artifacts, 2,688 validation periods and 4,370 holdout periods. Prometheus rule tests passed. |
| Docker Desktop | Both standard targets built and unpacked. The CI script exercised the worker offline and obtained HTTP 200 from the read-only API after retrying one early empty reply. Separately verified 503 without a database and 422 for an invalid date. |
| Disclosure review | Checked tracked content and reachable history for common credential formats and sensitive paths. Visually inspected the four local screenshots. The development history contains a personal email. Use only a reviewed snapshot with private metadata for public distribution. |
| Dependency warnings | Starlette warns about its httpx test transport. Evidently emits a syntax warning for a regular expression on first import. Both are pending upstream dependency review. |

## Hosted release evidence

- The [first hosted run](https://github.com/SujahathMSM/DriftWatt/actions/runs/50342904643) passed 83 tests and both image smoke tests. The manual [registry publication](https://github.com/SujahathMSM/DriftWatt/actions/runs/50344270267) tested source revision `75e8b9de1772fb3d6075c2278530b3407555e4f8` and pushed the API and worker. Anonymous GHCR manifest responses matched both [committed digests](../deployment/release/kustomization.yaml). The [deployment commit](https://github.com/SujahathMSM/DriftWatt/actions/runs/50345794110) passed CI separately.
- The preflight saved a private PostgreSQL dump, a hash of the served forecast and the identities of five bound volumes. The project permits a single Git source and namespace with an explicit list of resource kinds.
- The first cross-image drill aborted correctly, but the stricter verifier rejected a JSON-quoted readiness value. Added tests for both exact representations, a misleading negative string and a transport failure. The rerun recorded a failed `database-readiness` measurement in `dw-drill-9ad32e7a-7c5585b455-2-1` at 25%. The controller scaled candidate `7c5585b455` to zero. The script restored four stable `7cc8854b58` pods, checked service readiness and removed the drill resources. The live API stayed on `774b9fdc64` throughout that exercise.
- On the live API, revision 6c49ccdb78 passed five database-readiness checks at 25% and another five at 50%. All 60 sampled readiness requests succeeded. Four pods became ready on the pinned GHCR image. The forecast hash, five volume identities and seven active schedules were unchanged.
- Running a worker CLI inside the registry container triggered two out-of-memory restarts. The original MLflow process group alone used approximately 96% of its 2 GiB limit. A disposable MLflow instance with background job execution disabled passed experiment creation, an artifact round trip and model registration. Peak usage was 521 MiB with no restarts. The worker CLI passed in a separate pod using its own job limits.

## Ubuntu release evidence

- Verified the 38-file build archive against SHA-256 `bde7f7dfc9625ff687a6f85254aba40ea2f793c332309ebf8f27b2e401649c51`. The first 16 characters identify both imported images. Base revision `78ea5564f110f8db676146b19ed3bb98bec3e9e5`. No credentials or training datasets were transferred in the archive.
- k3s v1.37.4+k3s1 runs in a privileged Docker container with no published ports. Argo Rollouts v1.11.0 manages four API pods. PostgreSQL, MLflow, Prometheus, Grafana and the archive each have a bound PVC. Server-side validation passed. The API database reader lacks insert privileges.
- At 08:48:40 UTC, AnalysisRun `dw-drill-e01df45a-6bf7fc9f76-2-1` failed an intentionally inverted preview readiness check at the 25% step. The controller aborted revision 2. Candidate `6bf7fc9f76` scaled from one replica to zero by 08:48:51. All four stable `56995b64fb` replicas were ready. The script restored the original template, confirmed Healthy and removed the drill resources. The live API retained revision `774b9fdc64`. This exercised a separate Rollout with the same image. No live clients received a faulty build.
- Bootstrap ingestion, weather and backup completed. Score had no eligible labels, drift was warming up and retraining had no trigger. MLflow responded. Prometheus reported its target up and seven healthy rules. Grafana returned six panels and a healthy Prometheus datasource.
- From the Grafana pod, the API returned ready and both PostgreSQL and MLflow rejected connections. The API could still query PostgreSQL and the worker could query MLflow.
- Verified 48 eligible periods for 19 December before cutover. Stopped the Windows trial cleanly and enabled seven Europe/London CronJobs. Rollback remains manual.
- CronJob `forecast` launched `forecast-29959740` at 09:00:00 UTC, generated the weekly forecast at 09:00:08 and completed at 09:00:11. Verified the owner UID, scheduled timestamp, job log and API response independently. The earlier `verify-cutoff-1218` job also references the CronJob and was excluded from scheduling evidence.
- The API returned all 48 ordered half-hours of 19 December, from 24,012 to 36,942 MW. Latest input was 08:48:14 UTC on 18 December, before cutoff. Actual demand and forecast error are pending.
- Restored a fresh 18,554-byte PostgreSQL custom dump in a disposable pod with a private Unix socket. The complete forecast row matched the source byte-for-byte. Confirmed reader SELECT and denied INSERT privileges. Deleted the restore pod. The first scheduled backup and off-host disaster recovery still need verification.

## Evidence

| Area | Observed result |
| --- | --- |
| Regression | 78 tests passed in 52.51 seconds on PostgreSQL 18. One Starlette TestClient deprecation warning. No skips. |
| Canary drill | Verified manifest fields against [Argo Rollouts v1.11.0](https://github.com/argoproj/argo-rollouts/releases/tag/v1.11.0). Covered local and SSH execution, resource isolation, successful recovery and rejection of an analysis transport error. See controller evidence above. |
| Static checks | Ruff lint and format passed for the working tree. Strict mypy passed on 29 source files. |
| Data | Live samples returned two 48-period INDO days, 48 NDF periods, two regional flags and 24 weighted weather hours. These checks were separate from live forecast production. Replaying a real 48-period snapshot twice produced one insert. |
| Lineage | DVC status clean for 200 files, 85,709,681 bytes. The Phase 3 freeze verified. Three native bundles reloaded from local MLflow. Re-registering reused versions 1, 2 and 3. |
| Timing | Ordinary day, 46-period spring and 50-period autumn grids. Early runs and missing eligible inputs rejected. Forecast rows carry the cutoff, generation timestamp and last input time. |
| Concurrency | Four simultaneous forecast attempts produced one stored result per target. Re-running forecast and score preserved the original records. |
| HTTP | Two rounds of 120 requests using eight clients against the actual loopback server. All expected statuses matched. Mixed-request p95 was 154.59 then 172.11 ms. Included readiness, health, metrics, invalid date, missing score and OpenAPI. Forecast success paths with populated data ran in the isolated suite. These timings are specific to this laptop. |
| Failures | Missing database configuration returns 503 without credentials. A failed ingest rolled back snapshots and recorded only the exception class. A simulated NDF outage preserved local error and a retry cleared pending status. |
| Model lifecycle | Synthetic 31-day series in a disposable PostgreSQL schema with an isolated registry exercised Evidently, a real XGBoost fit, promotion, reloaded inference, rollback to weekly and refusal of repeated rollback. Invalid, slower, biased, insufficiently improved and overlapping candidates failed gate tests. Unknown research eligibility and corrupt artifacts were blocked. |
| Trial accounting | The isolated 31-day fixture counted 31 eligible scored days. Removing day 16 reduced the longest streak to 15. The Windows trial stopped before the first scheduled forecast. |
| Recovery | Two Windows drills restored five application tables into disposable databases and denied a reader write. SQLite integrity and all copied MLflow artifact bytes matched for three versions. The Ubuntu restore separately verified one populated forecast. |
| Monitoring | All four listeners bound exclusively to 127.0.0.1. Prometheus reported the target up and seven healthy rules. Promtool validated the rules and tested firing, clearing and startup silence. Grafana reported its database healthy, returned six panels for the dashboard and passed its Prometheus datasource health check. |
| Delivery | Both Dockerfile build checks passed. An alternate API image assembled from locked Linux wheels built locally. Kustomize rendered the resources. Tests checked service visibility, namespace, PVC references, role selection, schedules, analysis references, workflow triggers and publication conditions. |

## Findings and disposition

| Priority | Finding | Resolution or remaining exposure |
| --- | --- | --- |
| High · recovered | Windows Docker Desktop timed out enumerating WSL distributions. | The elevated restart stalled in Stop Pending. With no active WSL VM or sessions, terminated the stuck service process and restarted WSL. Distribution listing passed and Docker Engine 29.8.0 responded. Matched all five original IDs, verified two healthy Docker checks and three HTTP 200 responses. The disposable QA container was absent. The cause of the original hang remains undetermined. |
| High · mitigated | The Ubuntu worker export failed decompression and CRC checks. | Repacked the locked worker environment in a fresh stage, verified uncompressed OCI blobs by SHA-256, ran an offline smoke test and imported the verified archive. Investigate recurrence before relying on ordinary compressed exports. |
| High · fixed | Unquoted commas split PVC sync annotations into invalid keys. | Quoted all five annotation values, added regression checks and validated against the server. |
| Medium · fixed | Cluster registry lookups timed out with the default fallback resolver. | Configured reachable DNS upstreams on the dedicated k3s node and verified image pulls and service discovery. |
| Medium · fixed | PostgreSQL could not bind its random QA port. The previous range overlapped Windows exclusions. | Ask Windows for an available loopback port. The isolated rerun passed and shut down cleanly. |
| High · open | Thirty consecutive live days have not elapsed. | Count real target dates and review cluster job logs. No uptime or live accuracy claim is justified yet. |
| High · mitigated | PyTorch had a 42,018 MW autumn clock-change miss. A late training label could also have contaminated a historical candidate comparison. | PyTorch is quarantined. The live challenger requires receipts at the comparison boundary and passes a clock flag stress check. The synthetic stress test cannot prove generalization across future clock changes. |
| High · fixed | A failed benchmark fetch could prevent scoring even with valid INDO. | Transport outages now preserve local metrics and mark NDF pending. Invalid or conflicting source data still fails validation. |
| Medium · fixed | Alert labels conflicted with the scrape job label and a fresh installation could raise a premature forecast alert. | Preserve exporter labels. Apply a 26-hour first-forecast grace period. Verified rule transitions with promtool. |
| Medium · fixed | Backup YAML indentation and a duplicate Kustomize image field prevented rendering. | Corrected both. Added resource and schedule regression tests. |
| Medium · fixed | A clean checkout lacks the large research files used to recompute calibration. | Gate tests use the checked-in policy everywhere. The local run additionally verifies it against the original validation data. The hosted run passed without access to local research artifacts. |
| Medium · fixed | Windows kept a temporary restore database file locked. | Explicitly close the SQLite test connection. Both subsequent restore drills passed. |
| Medium · open | Drift calibration uses only four independent week pairs. Unverified historical weather delivery prevents a consistent weather model. | Collect more cutoff-qualified evidence, keep existing thresholds provisional and assess future changes on new data. |
| Medium · open | Backups share a host with primary storage. No DVC remote or off-host recovery drill. | Protect independent copies before relying on this installation. No backup retention automation outside the bounded local trial. |
| Low · open | Starlette warns that its current httpx test transport is deprecated. | All tests pass. Review the transport at the next dependency update. No new replacement package was introduced. |

## Repeatable checks

Use a separate PowerShell 7 process so the test DSN cannot affect a live shell. `kubectl kustomize` needs no cluster. The alert test requires the local monitoring binary. Run the final check only when the Windows trial is intentionally active.

```powershell
uv sync --project ops --locked
uv run --project ops --locked ruff check .
uv run --project ops --locked ruff format --check .
uv run --project ops --locked mypy src
pwsh -NoProfile -File .\scripts\test-postgres.ps1 -Operations
uv run --project ops --locked dvc status
kubectl kustomize deployment/k3s
.\.runtime\prometheus-3.17.0.windows-amd64\promtool.exe test rules deployment/k3s/alert-tests.yml
pwsh -NoProfile -File .\scripts\check-local.ps1
```

See [operations](operations.md) for cluster checks, recovery and repeating the drill. This report covers the checks performed and the known limitations. It cannot establish that all possible defects have been found.
