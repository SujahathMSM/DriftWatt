# DriftWatt in two minutes

Open the [results](../README.md#historical-evaluation), the screenshots below and the [deployment record](qa.md#ubuntu-release-evidence) in separate tabs. No login, live database or network tunnel is needed for this walkthrough.

| Time | Show | Say |
| --- | --- | --- |
| 0:00–0:20 | [Architecture](../README.md#how-the-system-works) | Every morning at nine in London, I forecast the next day's electricity demand in Great Britain. A short clock-change day has 46 half-hours, and a long one has 50. I use UTC timestamps so the repeated hour stays distinct. |
| 0:20–0:40 | [Validation](validation_strategy.md) | I replayed each historical cutoff. Late revisions stay out. Weather forecasts are archived, but I couldn't prove when past forecasts were delivered. I excluded them from training and serving so the two paths agree. |
| 0:40–1:00 | [Holdout](../README.md#historical-evaluation) and [SHAP](tree-shap.svg) | XGBoost improved on last week's demand by almost 18 percent across 4,370 half-hours. The national forecast was still better. PyTorch won validation but failed badly in the repeated hour, so I quarantined that model. |
| 1:00–1:20 | [Registry](#research-registry) | I started with weekly persistence. A new XGBoost candidate must win on 14 fresh paired days, clear the bias and latency limits and reproduce its predictions after reload. PostgreSQL records which version the next job will use. |
| 1:20–1:40 | [API and dashboard](#screenshots) | The API reads an immutable forecast. A separate job scores it when the actuals arrive. Here synthetic data deliberately crosses the error threshold. Drift and error can trigger evaluation. They cannot promote a model on their own. |
| 1:40–2:00 | [Canary and restore](qa.md#ubuntu-release-evidence) | I inverted a preview readiness check on an isolated copy. Argo aborted at 25 percent and the live revision stayed unchanged. The first scheduled forecast produced all 48 periods. I restored a dump in a disposable database and compared the entire row. |

## Screenshots

### API and monitoring

The local FastAPI instance exposes four read endpoints. Liveness checks the process. Readiness queries PostgreSQL. A missing forecast returns 404 and an unavailable store returns 503.

![DriftWatt OpenAPI documentation with health, readiness, forecast and score endpoints](screenshots/api.png)

Grafana queried a temporary Prometheus server scraping the API after 16 synthetic days of ingestion, forecasts and scoring. The horizontal axis shows scrape time. The 5,000 MW error comes from the deliberately alternating demand fixture in [the operations tests](../ops/tests/test_ops.py). These values do not measure real forecast quality.

![Synthetic QA dashboard showing error above its threshold, drift below its threshold and four successful jobs](screenshots/monitoring.png)

### Research registry

The MLflow UI below used a copy of the local research database. Run durations measure registration of the already fitted models. The cluster uses a separate registry.

![Three saved research runs in the DriftWatt MLflow experiment](screenshots/experiment.png)

![Model versions one through three, with the PyTorch version marked quarantined](screenshots/registry.png)

## Cluster evidence

The following excerpts are from the 18 December deployment checks on Ubuntu. The health check concerns the live API. The deliberately failed analysis ran against a separate Rollout.

```text
STATUS    READY   STABLE
Healthy   4       774b9fdc64

Rejected dw-drill-e01df45a-6bf7fc9f76-2-1 stable pods 4
Rollback verified 56995b64fb live API unchanged

NAME       SCHEDULED              LAST_SUCCESS
forecast   2026-12-18T09:00:00Z   2026-12-18T09:00:11Z
```

## Optional live check

On the authorized Ubuntu host, run the [read-only checks](operations.md#operate-the-private-ubuntu-cluster). Check the rollout phase and ready replica count before showing the dated forecast. Keep credentials, kubeconfig, private hostnames and connection details off screen. The canary drill is a separate exercise that creates temporary resources.
