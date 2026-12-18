# DriftWatt model card

**Decision on 17 December 2026 · Research only. No model approved for deployment.**

PyTorch had the lowest pooled rolling validation MAE and was selected before the final test. XGBoost had the lowest final MAE of the three trained models. Elexon's National Demand Forecast (NDF) beat every local model on both sets. The PyTorch candidate had an extreme clock-change failure. Do not promote it.

## Intended use

Forecast Great Britain's Initial National Demand Outturn (INDO) in average MW for each half hour of the next London calendar day. A forecast originates at 09:00 Europe/London and contains 46, 48 or 50 intervals. Use this run for research, comparison and pipeline validation. It has no operational approval for dispatch, procurement or trading.

## What the models knew

The training source is [Elexon Insights](https://bmrs.elexon.co.uk/demand-forecast). Source publication timestamps govern historical eligibility. Live replay also requires receipt before cutoff. National demand excludes the transmission-system-only components. The target day's INDO and NDF are never predictors.

All three models use 19 numeric features. They include demand two and seven calendar days earlier, regional holidays, sine and cosine encodings of local hour and day of year, seven weekday indicators, British Summer Time, the repeated-hour flag and two lag-adjustment flags. Clock rules are in the [validation strategy](validation_strategy.md).

The weather archive provides [forecast lead times](https://open-meteo.com/en/docs/previous-runs-api). The stored backfills do not establish when those values reached the API. All three models omit weather for training and inference. No observed weather, estimated delivery timestamps or imputed forecast values enter this run. The effect of weather remains unmeasured.

## Model development

Four expanding training windows each precede a 14-day validation block. The blocks cover 2,688 half hours across four seasons. Optuna sampled six configurations per family with seed 317. Every trial reused the same validation dates. The objective was pooled MAE. All selected configurations were refitted on 28,798 periods from 8 January 2025 through 30 August 2026. The last eligible fit cutoff was 31 August at 08:00 UTC.

| Family | Frozen configuration | Validation MAE (MW) |
| --- | --- | ---: |
| PyTorch | 19 → 64 → 32 → 1, ReLU, AdamW, learning rate 0.001353, weight decay 0.001332, batch 512, 20 epochs | 1,726.58 |
| XGBoost | Histogram trees, 120 rounds, depth 7, learning rate 0.06491, minimum child weight 12 | 1,803.05 |
| Ridge | Standardized linear regression with L2 penalty, alpha 714.6412 | 1,875.72 |
| Weekly | Same local half hour one week earlier | 2,082.06 |
| NDF | Latest eligible national forecast per interval | 810.99 |

## Final evaluation

All 4,370 half hours from 1 September through 30 November 2026 had eligible NDF comparisons. Models stayed fixed. Later forecast origins could use earlier observations from this quarter as they became eligible lag inputs. No test labels were used to update weights, tune parameters or change the selection.

| Forecast | MAE (MW) | RMSE (MW) | MAPE | Bias (MW) |
| --- | ---: | ---: | ---: | ---: |
| NDF | 721.65 | 966.04 | 2.79% | −23.94 |
| XGBoost | 1,645.06 | 2,219.57 | 6.28% | −191.20 |
| Ridge | 1,694.84 | 2,237.48 | 6.50% | −94.26 |
| PyTorch | 1,695.21 | 2,334.41 | 6.35% | −483.05 |
| Weekly | 2,002.81 | 2,700.55 | 7.50% | −823.31 |

Negative bias means demand was underpredicted on average. XGBoost reduced MAE by 17.86% relative to weekly persistence. Its MAE was still more than twice NDF's. PyTorch had the lowest local MAE in September and October, then underperformed even the weekly baseline in November. The final quarter covers autumn only. These results do not establish a year-round ranking or statistical significance.

## Clock-change incident

On 25 October 2026 at 01:30 UTC, during the second occurrence of 01:30 London time, INDO was 20,333 MW. PyTorch predicted 62,350.86 MW. The corresponding XGBoost prediction was about 22,216 MW. The original 42,017.86 MW absolute error remains in every reported PyTorch metric. Another pair of large PyTorch errors occurred on 1 November when the weekly source hour was ambiguous.

The trained scaler amplified rare binary flags. The repeated-hour flag became 119.99 after standardization. The two adjusted-lag flags each became 59.99. All three were active together. A diagnostic using the same frozen network, changing only the repeated-hour bit on that row, changed the output by approximately 69,471 MW. This is a sensitivity check on an artificial combination of flags. It establishes instability, not a corrected forecast.

A future experiment should keep binary indicators unscaled and explicitly exercise clock changes during development. Evaluate it on fresh data before promotion. Do not fit a correction, choose another model or calibrate a deployment threshold on this quarter.

## XGBoost explanation

![Largest absolute XGBoost contributions](tree-shap.svg)

The weekly lag averaged 2,903.40 MW of absolute TreeSHAP contribution and the two-day lag averaged 1,170.42 MW. These values describe movement from the model's base prediction. They are neither forecast errors nor evidence of causality. Correlated lags can share credit. The maximum reconstruction discrepancy across all test predictions was 0.0422 MW. The explanations apply only to XGBoost.

[Experiment protocol](training.md) · [Full results by season, month and hour](phase-3-results.md) · [Phase review](phase-3-review.md)

Contains BMRS data © Elexon Limited copyright and database right 2025–2026. [BMRS licence](https://www.elexon.co.uk/bsc/data/balancing-mechanism-reporting-agent/copyright-licence-bmrs-data/). Contains public sector information licensed under the [Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/).
