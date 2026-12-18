# Forecast inputs and rolling validation

## Reproduce the development run

Run these commands from the repository root after `uv sync --locked`.

```powershell
uv run --locked python -m driftwatt.development
uv run --locked python -m driftwatt.backtest
```

The first command reuses available raw captures and fetches missing dates. A fresh checkout needs network access. The second command runs offline. The four target windows each cover eight days, including both transition Sundays and the following Sundays. Seven preceding dates per window supply the demand lags. This gives 60 input dates and 32 forecast origins. Each development date points to one SHA-256 checked raw capture.

| Local file | Contents |
| --- | --- |
| data/snapshots/phase2.json | Date to raw snapshot digest mapping |
| data/processed/phase2/periods.csv | UTC keys, feature source times, adjustments, forecasts, actual demand and NDF |
| data/processed/phase2/metrics.json | Coverage, manifest checksum and overall, daily, hourly and seasonal metrics |

The original manifest checksum was `a9dfccf808461ed3d09007f0930675227eecac4d2f2056cec25b5cd9ea7cc8e5`. A new download includes new receipt times and may include revisions. Preserve the manifest and referenced files for exact replay. These files are ignored by Git until data versioning is introduced.

## Input contract

For target T, D is T−1. Forecast at 09:00 Europe/London on D. All intervals and publication timestamps are keyed in UTC. The calendar follows local market dates. See [source definitions](data.md).

- Demand uses INDO at T−2 and T−7. Select the most recent source publication at or before the cutoff. Live operation also requires local receipt by then. A genuine missing lag aborts that forecast.
- Match by local date, hour, minute and occurrence of the hour. When both occurrences of an autumn target hour map to one normal source hour, reuse that source and flag the second match. When the source alone repeats the hour, use the first occurrence and flag it. If the source day skipped 01:00 or 01:30 in spring, use 02:00 or 02:30 and flag it. No unrelated missing observations are filled. The weekly baseline uses this same rule.
- Deterministic calendar columns include local hour and minute, Monday-based weekday, weekend, month, day of year, repeated-hour flag and British Summer Time. These are known at scheduling time.
- Regional bank holidays are separate flags. A calendar already retrieved at cutoff takes precedence. For historical 2025 only, the fallback schedule comes from the [government calendar revision](https://github.com/alphagov/frontend/blob/a1f643ddd6d9c5bd42adc78c16bd45f2e31a2297/lib/data/bank-holidays.json) made public by [PR 4465](https://github.com/alphagov/frontend/pull/4465) on 28 November 2024. Its merge timestamp records public availability. It is disabled in live mode. Extend the verified schedule before using other historical years.
- The population-weighted previous_day2 forecast for each UTC hour supplies both half hours. A [48-hour lead](https://open-meteo.com/en/docs/previous-runs-api) does not prove delivery by the cutoff. All 768 weighted hourly values in this backfill arrived after the applicable cutoff. No weather enters the baseline or fills the missing feature. Use pre-cutoff captures or verifiable historical evidence before fitting weather-dependent models.

The shared entry point is `features.build(history, target, live=...)`. Call `FeatureRow.values()` for model inputs. It rejects missing weather or holiday flags. The explicit `require_weather=False` option omits temperature throughout a demand-only experiment. Never feed the audit CSV directly into a model. It also contains the scoring label and NDF benchmark.

## Backtest contract

Each supplied target advances the origin by calendar date. The sample contains intentional gaps across seasons. At each origin the expanding training pool contains only earlier supplied targets through T−2 whose labels are available by this cutoff. Each feature row retains its own original cutoff. An earlier target may join a later training fold after its label becomes available. Do not tune using future folds or fit preprocessing globally.

The weekly baseline has no parameters and uses all 32 origins, including those with empty training pools. The framework accepts a predictor taking a Fold and returning exactly one finite estimate per period in order. Fit future models within the fold, with a sufficient warm-up and the same evaluation dates across models. The breadth of this development sample is insufficient for model selection.

The final test covering **1 September–30 November 2026** stayed sealed until the Phase 3 freeze. The development loader and fold generator reject dates on or after 1 September 2026 before loading the data. All Phase 2 target dates and their lag sources are in 2025. The [Phase 3 protocol](training.md) extends historical holiday coverage to 2026 and records the final evaluation. Future promotion checks need an independent window.

The scoring label is the latest INDO in the pinned input set. NDF is an external comparator only. Errors use forecast minus actual, so positive bias means overprediction. MAE, RMSE and bias are in MW. MAPE is the mean absolute relative error times 100. INDO must be positive. Metrics are period-weighted. The repeated autumn hour contributes both observations, and the absent spring hour contributes none.

[Measured development results](phase-2-review.md)
