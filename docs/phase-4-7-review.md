# DriftWatt interview review

## Phase 4 · Lineage and model promotion

DVC records the 200-file snapshot. MLflow holds three research versions and their evidence. A fresh evaluation and an explicit release are required before changing the scheduled predictor.

1. **What is the difference between DVC and MLflow?** The DVC pointer identifies the input directory by content. MLflow links training runs to parameters, metrics, code, data IDs and model artifacts. Reproduction also requires access to the underlying files.
2. **Why keep a separate operations lock?** The Phase 3 freeze includes the original lockfile. Updating it silently would break verification of the historical experiment. Operations has an independent pinned environment.
3. **Why start with weekly persistence?** The validation winner failed a repeated-hour stress case. The historical test was already inspected. Starting with a simple incumbent preserves a fair opportunity to evaluate a challenger on newly collected dates.
4. **What prevents leakage at promotion?** The candidate trains before a purged day. Both candidate and incumbent face the same 14 later days. The pipeline rejects overlapping training histories and checks delivery times before building inputs.
5. **Why separate registry status and serving state?** A registry write and a PostgreSQL transaction can fail independently. The active release changes only after a complete artifact reload and prediction check. An orphan registry entry stays inactive.

**CV bullet** · Versioned 200 data files with DVC, registered three MLflow models and tested a promotion gate covering error, bias, latency, data integrity and clock changes.

Suggested commit message — `feat: track data and model lineage and gate challenger promotion`

## Phase 5 · API, containers and CI

FastAPI reads immutable forecasts and scores from PostgreSQL. Separate API and worker images run on Ubuntu. GitHub Actions tested both images on a hosted runner and published the approved source revision to GHCR.

1. **Why precompute forecasts?** The cutoff defines one defensible answer for each target. Precomputation also lets API reads continue when upstream providers or the registry are offline.
2. **What is the difference between liveness and readiness?** Liveness shows the API process can respond. Readiness queries the forecast table. A database outage removes the instance from ready traffic without forcing a restart loop.
3. **How do clients distinguish failure cases?** An invalid date returns 422, an unavailable resource returns 404 and a database problem returns a redacted 503. Unsupported writes return 405.
4. **Why two images?** Serving needs FastAPI, PostgreSQL and metrics. Heavy training libraries belong in the worker. The serving role can only read forecasts and job evidence.
5. **How is a pull request isolated?** Tests use disposable credentials, a local database and a hosted runner. Checkout credentials are discarded. Only a manual run on main with publication selected can write packages after verification. No home runner is exposed.

**CV bullet** · Built a PostgreSQL-backed forecasting API and verified 240 loopback requests, read-only access, error handling and concurrent forecast idempotency.

Suggested commit message — `feat: serve daily forecasts and define hosted build checks`

## Phase 6 · GitOps and canary design

Argo CD Core reads the digest-pinned Kustomize overlay from the public repository. Argo Rollouts manages the canary. The initial release used private preloaded images and serves as an offline fallback.

1. **Why pull-based delivery behind CGNAT?** Argo CD initiates an outbound connection to Git and reconciles the desired state inside the cluster. CI requires no route into the home network.
2. **How accurate are the canary weights?** Four replicas approximate one new pod at 25% and two at 50%. Connection reuse and uneven load can change actual request shares.
3. **How is the new revision tested?** The preview Service targets the canary. Each analysis expects five readiness responses. That catches database connectivity faults. It cannot establish forecast quality.
4. **How did you verify rollback?** I used a pinned GHCR API candidate and inverted a preview readiness check in an isolated Rollout. Argo rejected the second revision and scaled its pod to zero. The drill restored the original template and checked readiness, replica count and the unchanged live revision. A model rollback is a separate database operation tested in isolation.
5. **Does a PVC provide disaster recovery?** A PVC can survive a pod restart. A single-node storage failure can destroy the PVC and local backups together. Recovery requires a separately protected copy and a proven restore.

**CV bullet** · Deployed a four-replica forecasting API on k3s and verified Argo Rollouts aborted an isolated 25% canary while the live API stayed on its stable revision.

Suggested commit message — `feat: define pull-based k3s deployment and canary checks`

## Phase 7 · Scheduled operations and continuous training

Seven jobs run on the private k3s cluster with Prometheus and Grafana. The Windows trial is stopped. A synthetic lifecycle verified retraining, promotion and rollback. Live quality and uptime evidence will accrue over time.

1. **How were the triggers selected?** Seven-day MAE cutoffs use development percentiles. The normalized quantile drift cutoff uses consecutive week pairs. Four drift examples make the threshold provisional. A monthly trigger provides a separate evaluation opportunity.
2. **Why distinguish drift and error?** A shift in lagged demand can occur before labels arrive and can be harmless. MAE directly measures forecast quality once labels are available. Both trigger evaluation. Neither automatically justifies promotion.
3. **How is benchmark coverage handled?** Score the forecast against all available validated INDO slots. Compare NDF with the local model only on identical eligible timestamps. Report the matched count. Retry transport outages separately.
4. **What if retraining is triggered twice?** A PostgreSQL advisory lock serializes release decisions. A recorded candidate blocks immediate reuse of its comparison dates. The next decision needs a fresh comparison period.
5. **What proves the trial ran for 30 days?** Inspect production generation times, score completeness, real target dates, successful job history and monitoring gaps. An accelerated test can verify the decision logic without providing real uptime evidence.

**CV bullet** · Implemented daily scoring, Prometheus alerts, a Grafana dashboard and Evidently drift reporting, then verified XGBoost promotion and rollback in an isolated 31-day simulation.

Suggested commit message — `feat: schedule forecasting and monitor gated retraining`

[Runbook](operations.md) · [QA results and open risks](qa.md)
