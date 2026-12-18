# Phase 3 experiment protocol

## Reproduction

Use Python 3.12 from the project root. No GPU, credentials, AWS account or paid data service is required. On a fresh checkout these commands download public source data, fit the three models, evaluate them, and produce the tables and chart.

```powershell
uv sync --locked
uv run --locked python -m driftwatt.training_data
uv run --locked python -m driftwatt.train
uv run --locked python -m driftwatt.holdout
uv run --locked python scripts/phase3_report.py
```

In this workspace the run is complete. The training command refuses to retune once a freeze or test manifest exists. To inspect results without accessing the network or refitting, use the [saved results](phase-3-results.md) or run `uv run --locked python scripts/audit_phase3.py`. The audit checks coverage, cutoffs, metrics, hashes and SHAP reconstruction. An unchanged frozen run can be replayed locally with the holdout command. That replay does not create new independent test evidence.

The snapshots, model weights and period records are local and ignored by Git. Keep the original manifests and files together for exact reproduction. Fresh downloads may contain provider corrections. A dependency lock alone cannot pin the source data.

## Validation design

The development history spans 1 January 2025 through 31 August 2026. The first seven days supply demand lags. The same 19 columns feed all three estimators. The weekly baseline and NDF are comparators. Neither forecast is a model input.

For each window, fit once on the expanding prefix, then advance the forecast origin daily at 09:00 London time. Each day uses only its own eligible features. Earlier actuals in the window can become lags for later dates once published. Model weights remain fixed throughout each window. All timestamps are UTC internally.

| Forecast window | Last training target | Training periods | Validation periods |
| --- | --- | ---: | ---: |
| 1–14 Sep 2025 | 30 Aug 2025 | 11,278 | 672 |
| 1–14 Dec 2025 | 29 Nov 2025 | 15,648 | 672 |
| 1–14 Mar 2026 | 27 Feb 2026 | 19,968 | 672 |
| 1–14 Jun 2026 | 30 May 2026 | 24,382 | 672 |

The day before the first target is incomplete at its forecast cutoff and excluded from fitting. Training labels must have been published by that cutoff. Training features are reconstructed at their own historical cutoff. Ridge and the neural network standardize inputs using training statistics only. The neural network also standardizes training labels. Its forecasts are converted back to MW before evaluation.

Each model gets six Optuna trials with a seeded random sampler (317). The objective is pooled MAE over 2,688 periods. Hyperparameter sampling and minibatch shuffling never determine temporal splits. There is no test-dependent pruning, early stopping or model switching.

| Model | Search space |
| --- | --- |
| Ridge | Log-uniform alpha 0.1–1,000 |
| XGBoost | 80–240 trees in steps of 40, depth 3–7, learning rate 0.03–0.15 on a log scale, minimum child weight 5–30 |
| PyTorch | First layer 32 or 64 units, second half as wide, 20 or 35 epochs, learning rate 0.001–0.005 and weight decay 0.00001–0.01 on log scales |

Refit each winning configuration through 30 August 2026, using labels available by 31 August at 08:00 UTC. Save each model plus its transformation parameters. Verify predictions after reload. Select the candidate by validation MAE. Record SHA-256 checksums for the artifacts, development manifest, dependency lock and training modules before acquiring the reserved quarter.

The final test covers 1 September through 30 November 2026. The weights remain fixed for the quarter. Each day may use demand observed earlier in the quarter at the two allowed lags. Scoring happens separately. The quarter has now been evaluated. Keep it out of further tuning and promotion decisions.

## Evidence and outputs

| Path | Purpose |
| --- | --- |
| data/snapshots/phase3/ | Separate development and final manifests with their verified source captures |
| artifacts/phase3/freeze.json | Selected model, fit boundaries, parameter values, feature order and hashes |
| artifacts/phase3/ | Ridge coefficients, PyTorch state dictionary, XGBoost UBJ and model transforms |
| data/processed/phase3/trials.json | All 18 Optuna trials and per-window MAE |
| data/processed/phase3/validation/ | Out-of-window forecasts from the selected hyperparameters and scores |
| data/processed/phase3/test/ | Frozen forecasts, scores, per-period SHAP values, summary and receipt |

The [Phase 2 rules](validation_strategy.md) govern lag matching and availability. The published [GOV.UK schedule](https://github.com/alphagov/frontend/blob/a1f643ddd6d9c5bd42adc78c16bd45f2e31a2297/lib/data/bank-holidays.json) covers 2025 and 2026. Scotland's additional holiday on 15 June 2026 is available from the [government announcement](https://www.gov.scot/news/world-cup-bank-holiday-confirmed/) on 5 February 2026 at 10:45 UTC. The model projection deliberately excludes weather for every row because the historical captures do not establish pre-cutoff receipt. Use the identical projection for serving these weights.

Contains BMRS data © Elexon Limited copyright and database right 2025–2026. [BMRS licence](https://www.elexon.co.uk/bsc/data/balancing-mechanism-reporting-agent/copyright-licence-bmrs-data/). Contains public sector information licensed under the [Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/).
