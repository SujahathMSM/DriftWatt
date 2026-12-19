# DriftWatt

**Day-ahead electricity demand for Great Britain** · [Two-minute demo](docs/demo.md) · [Model card](docs/model_card.md) · [QA evidence](docs/qa.md)

At **09:00 Europe/London** each morning, DriftWatt forecasts national demand in MW for every half-hour of the next market day. After the day ends, it scores the forecast against Elexon's Initial National Demand Outturn (INDO) and compares it with the National Demand Forecast (NDF) published by the same cutoff.

**What happened in testing?** XGBoost cut mean absolute error by 17.86% versus weekly persistence. NDF won overall. A PyTorch model that led validation missed one repeated autumn hour by 42,018 MW. That failure changed the release policy. The live system uses weekly persistence while a challenger earns promotion on fresh data.

## How the system works

```mermaid
flowchart LR
    E["Elexon · INDO and NDF"] --> I["Ingest and validate"]
    H["GOV.UK holidays"] --> I
    W["Open-Meteo"] --> C["Separate forecast archive"]
    I --> P[("PostgreSQL")]
    P --> F["09:00 forecast"]
    F --> P
    P --> S["Score and check drift"]
    S --> T["Evaluate XGBoost"]
    T --> M[("MLflow")]
    T --> G{"Pass release gate?"}
    G -->|Yes| R["Record new release"]
    R --> P
    G -->|No| K["Keep incumbent"]
    P --> A["Read-only FastAPI"]
    A --> B["Prometheus and Grafana"]
```

Inputs carry publication or receipt times. A late observation cannot become a feature for a past cutoff. UTC keys distinguish the two autumn clock hours, while the London date selects 46, 48 or 50 settlement periods. Forecast weather is collected separately because the historical archive cannot establish delivery before cutoff. [Validation design](docs/validation_strategy.md) · [Training protocol](docs/training.md)

## Daily operations

The API serves dated forecasts and scores from PostgreSQL. Scheduled workers capture cutoff-safe inputs, forecast the next London day, score against INDO and compare with eligible NDF periods. A weekly baseline serves until an XGBoost challenger passes a fresh paired evaluation. MLflow stores the evidence and PostgreSQL records releases and rollbacks.

The private Ubuntu k3s cluster owns the schedule. Four API replicas serve requests inside the cluster. An isolated Argo Rollouts drill rejected a canary at 25% and restored the stable revision. The Windows supervisor is stopped. The [runbook](docs/operations.md) covers authenticated access and recovery. A live 30-day performance record is still pending.

[Operations and rollback](docs/operations.md) · [QA findings](docs/qa.md) · [Phase 4–7 interview notes](docs/phase-4-7-review.md)

### First live run

On 18 December 2026 the k3s scheduler generated 48 weekly predictions for 19 December, eight seconds after cutoff. The latest input arrived at 08:48:14 UTC. The full forecast matched after a database restore. This verifies scheduling and recovery. Live accuracy requires the corresponding outturns.

[Monitoring, registry and API screenshots](docs/demo.md#screenshots) · [Canary evidence](docs/qa.md#ubuntu-release-evidence) · [Release process](docs/release.md)

## Historical evaluation

PyTorch led rolling validation. XGBoost achieved the lowest test MAE among the three trained models, improving on the weekly baseline by 17.86%. NDF was more accurate than every local model. All 4,370 periods in September–November 2026 had a matched NDF forecast.

| Forecast | MAE (MW) | RMSE (MW) | MAPE | Bias (MW) |
| --- | ---: | ---: | ---: | ---: |
| NDF | 721.65 | 966.04 | 2.79% | −23.94 |
| XGBoost | 1,645.06 | 2,219.57 | 6.28% | −191.20 |
| Ridge | 1,694.84 | 2,237.48 | 6.50% | −94.26 |
| PyTorch | 1,695.21 | 2,334.41 | 6.35% | −483.05 |
| Weekly baseline | 2,002.81 | 2,700.55 | 7.50% | −823.31 |

**Research only.** The PyTorch candidate made a 42,018 MW error during the repeated autumn hour. The [model card](docs/model_card.md) documents the diagnosis. Weather remains excluded until historic delivery times can be verified.

[Training and replay](docs/training.md) · [Hourly and seasonal results](docs/phase-3-results.md) · [Interview review](docs/phase-3-review.md)

## Try it without credentials

Use Python 3.12, uv and kubectl from the repository root. This check uses local fixtures with no cluster, cloud account or data API key. The first sync downloads locked dependencies.

```sh
uv sync --project ops --locked
uv run --project ops --locked python -m pytest -q tests ops/tests -m "not postgres"
uv run --project ops --locked python -m uvicorn driftwatt.operations.api:app --host 127.0.0.1 --port 8000
```

Open [API docs](http://127.0.0.1:8000/docs) and [liveness](http://127.0.0.1:8000/healthz). Without PostgreSQL, readiness and forecast queries return 503. Stop the server with Ctrl+C. For database-backed tests, use the [verification steps](#verification) below.

## Run locally

From this directory in PowerShell, with uv and Python 3.12 available, run

```powershell
uv sync --locked
uv run --locked python -m driftwatt fetch 2025-01-15
```

The default mode fetches actual demand, benchmark forecasts, forecast temperatures for six cities and two regional holiday calendars. Each command takes a **target date**. Use a completed date for actual demand. To acquire actuals and inputs separately, run

```powershell
uv run --locked python -m driftwatt fetch 2025-03-30 --mode actual
uv run --locked python -m driftwatt fetch 2025-10-26 --mode inputs
```

The CLI reports NDF coverage and the number of weather hours verifiably received before cutoff. Historical captures can show zero verified hours even when all temperatures are present. See the [data contract and limitations](docs/data.md).

### Replay offline

Raw responses go to `data/raw/<date>/<sha256>.json`. Normalized records go to `data/processed/<date>/`. Both directories are excluded from Git.

```powershell
$sample = Get-ChildItem -LiteralPath data/raw/2025-01-15 -File | Select-Object -First 1
uv run --locked python -m driftwatt replay $sample.FullName
```

### PostgreSQL

Use a dedicated database. Provide its connection string via the process environment variable `DRIFTWATT_DSN`. Keep credentials outside the repository. The schema initializer creates missing tables and indexes in the connection's current schema. To persist the example above, run

```powershell
uv run --locked python -m driftwatt init-db
uv run --locked python -m driftwatt replay $sample.FullName --postgres
```

The same flag works for fetch. A new download preserves a new capture. Replaying an existing digest does not duplicate database rows.

## Verification

```powershell
uv lock --check
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --project ops --locked mypy src
uv run --locked pytest -q
```

Offline tests use synthetic inputs. The PostgreSQL test skips unless `DRIFTWATT_TEST_DSN` points to a test database with schema creation rights. It creates an isolated schema and rolls back its transaction.

On Windows with PostgreSQL 18 installed, run the complete suite from the project root in a separate PowerShell process. The helper starts a temporary loopback-only database, optionally replays a local capture twice, and shuts down and removes the test database.

```powershell
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\scripts\test-postgres.ps1 -Operations
```

## Phase 2 development results

Run the development backtest from the project root. The first command acquires missing dates and pins the raw snapshots. The second replays them offline.

```powershell
uv run --locked python -m driftwatt.development
uv run --locked python -m driftwatt.backtest
```

The 32 sampled days in 2025 cover four seasons and both clock changes. NDF was available for 97.53% of periods. The matched rows compare exactly the same half hours.

| Forecast | Periods | MAE (MW) | RMSE (MW) | MAPE | Bias (MW) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Weekly baseline, all | 1,536 | 2,111.56 | 2,931.51 | 8.42% | +744.25 |
| Weekly baseline, matched | 1,498 | 2,105.48 | 2,929.42 | 8.38% | +802.38 |
| NDF, matched | 1,498 | 745.97 | 990.14 | 2.92% | +220.13 |

These development results exclude late weather. The separate final quarter was evaluated in Phase 3. See the [validation strategy](docs/validation_strategy.md) and [Phase 2 results](docs/phase-2-review.md).

## Delivery and limitations

- [GitHub Actions](https://github.com/SujahathMSM/DriftWatt/actions/workflows/verify.yml) verifies the code and smoke-tests both images. Manual [GHCR publication](https://github.com/SujahathMSM/DriftWatt/actions/runs/50344270267) and deployment are separate decisions. Argo CD reads the [digest-pinned release](deployment/release/kustomization.yaml) from Git.
- The original private images remain available on the node for recovery. Local persistent volumes and backups share one host. External alert delivery and off-host recovery are pending.
- The DVC pointer identifies 200 source files. Raw data and model weights stay out of Git. See [reproduction options](docs/reproduction.md) for a fresh run or an exact replay with the original files.
- [AWS rehearsal](docs/aws.md) ran SageMaker Local Mode in Docker, verified rejection and replayed 48 batch predictions. Terraform mock tests cover the V1 CodePipeline and budget. The managed run is pending. The live deployment uses no AWS resources.

## Data credits

Contains BMRS data © Elexon Limited copyright and database right 2025–2026. [BMRS data licence](https://www.elexon.co.uk/bsc/data/balancing-mechanism-reporting-agent/copyright-licence-bmrs-data/)

[Weather data by Open-Meteo.com](https://open-meteo.com/) under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Forecast temperatures are trimmed to GB settlement days and population weighted. Use the free API only within [its terms](https://open-meteo.com/en/terms).

Contains public sector information licensed under the [Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/). See [population sources and holiday coverage](docs/data.md).

[Project progress](PROGRESS.md) · [Phase 1 review](docs/phase-1-review.md) · [Phase 2 review](docs/phase-2-review.md)
