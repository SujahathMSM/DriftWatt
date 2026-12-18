# Phase 2 review

## What the baseline establishes

Across 32 development days, Elexon's national forecast had lower absolute error than last week's demand in every sampled season. Both forecasts tended to overpredict. These windows deliberately include clock changes, so this is a development check and cannot establish annual performance.

| Forecast | Periods | MAE (MW) | RMSE (MW) | MAPE | Bias (MW) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Weekly, all | 1,536 | 2,111.56 | 2,931.51 | 8.42% | +744.25 |
| Weekly, matched | 1,498 | 2,105.48 | 2,929.42 | 8.38% | +802.38 |
| NDF, matched | 1,498 | 745.97 | 990.14 | 2.92% | +220.13 |

NDF coverage was 97.53%. On 15 July 2025 the available publications covered the first 10 periods. Periods 11–48 were absent in the bounded lookup. A later forecast would have violated the cutoff. The matched comparison drops those periods from both sides. Every period has equal weight.

### Matched errors by season

| 2025 target dates, inclusive | Season | Periods | Weekly MAE (MW) | NDF MAE (MW) |
| --- | --- | ---: | ---: | ---: |
| 13–20 January | Winter | 384 | 2,546.15 | 833.04 |
| 30 March–6 April | Spring | 382 | 2,651.14 | 903.00 |
| 14–21 July | Summer | 346 | 1,530.15 | 519.25 |
| 26 October–2 November | Autumn | 386 | 1,642.82 | 707.18 |

### Matched errors by London hour

The weekly baseline struggled most during 15:00–15:59. NDF's largest hourly MAE was at 14:00. In Phase 3, check afternoon residuals before attributing them to weather, holidays or other causes.

| Hour starting | Periods | Weekly MAE (MW) | NDF MAE (MW) |
| --- | ---: | ---: | ---: |
| 00:00 | 64 | 1486.19 | 445.30 |
| 01:00 | 64 | 1415.33 | 473.45 |
| 02:00 | 64 | 1275.09 | 484.61 |
| 03:00 | 64 | 1346.86 | 462.44 |
| 04:00 | 64 | 1396.03 | 465.05 |
| 05:00 | 62 | 1388.69 | 384.45 |
| 06:00 | 62 | 1421.60 | 447.90 |
| 07:00 | 62 | 1631.34 | 777.53 |
| 08:00 | 62 | 1830.08 | 692.77 |
| 09:00 | 62 | 2179.63 | 760.74 |
| 10:00 | 62 | 2799.48 | 904.84 |
| 11:00 | 62 | 3127.08 | 1138.58 |
| 12:00 | 62 | 3227.24 | 1134.68 |
| 13:00 | 62 | 3293.61 | 1233.27 |
| 14:00 | 62 | 3320.60 | 1280.21 |
| 15:00 | 62 | 3396.29 | 1135.90 |
| 16:00 | 62 | 3236.65 | 1069.66 |
| 17:00 | 62 | 3016.92 | 1023.60 |
| 18:00 | 62 | 2439.92 | 874.84 |
| 19:00 | 62 | 1912.90 | 725.02 |
| 20:00 | 62 | 1362.44 | 589.90 |
| 21:00 | 62 | 1317.95 | 588.58 |
| 22:00 | 62 | 1415.37 | 470.85 |
| 23:00 | 62 | 1410.73 | 384.27 |

[Validation design](validation_strategy.md) · [Data contract](data.md)

## Five interview questions

### 1. Why is a two-day lag the most recent complete demand profile?

For a Wednesday target the origin is Tuesday at 09:00 London time. Most of Tuesday has yet to happen. Monday is the latest complete day. I still check each reading's publication timestamp before using it. The second profile comes from the previous Wednesday.

### 2. Why is shifting by 336 rows unsafe?

A London week containing a clock change can have 334 or 338 half hours. I match local calendar dates and wall times using UTC keys. I define explicit rules for repeated and nonexistent times and flag affected rows. Six weekly matches in this sample required special handling.

### 3. How do you avoid leakage in a rolling backtest?

At each origin I rebuild features as of their own original cutoffs. I admit earlier training labels only if they were published by the current cutoff, excluding the partly observed day. The prediction function receives the training examples and target features. The evaluator looks up the target labels and NDF separately after prediction. Tests inject late corrections and require earlier forecasts to stay unchanged.

### 4. Why leave the weather column blank after downloading forecasts?

The previous_day2 suffix identifies a 48-hour forecast horizon. Our historical responses have no verified pre-cutoff access timestamp. I keep the retrieval time and reject late values. I tested the same hourly alignment with eligible fixtures and excluded all late weather in this run. The weekly baseline only needs demand. The weather-dependent model interface refuses incomplete rows.

### 5. What makes the comparison with NDF fair?

I select the most recent eligible national forecast per interval at the same cutoff and compare on the common set. The weekly MAE was 2,105.48 MW against 745.97 MW for NDF on 1,498 matched periods. I also show the baseline on all 1,536 periods to expose the effect of incomplete benchmark coverage. No thresholds or deployment decisions were derived from this sample.

## CV bullet

Built a rolling-origin backtest for Great Britain electricity demand, enforcing publication cutoffs and daylight-saving rules across 1,536 half-hour periods and benchmarking a seasonal baseline against 1,498 matched national forecasts.

## Suggested commit

`feat: add cutoff-safe GB demand features and rolling weekly benchmark`

Contains BMRS data © Elexon Limited copyright and database right 2025. [BMRS licence](https://www.elexon.co.uk/bsc/data/balancing-mechanism-reporting-agent/copyright-licence-bmrs-data/)
