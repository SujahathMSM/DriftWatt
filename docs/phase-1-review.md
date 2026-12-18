# Phase 1 review

## Recap

DriftWatt ingests Elexon demand and forecast revisions, six cities of forecast temperature and regional bank holidays. Raw snapshots support offline replay. Validation checks units, times, completeness and publication eligibility before normalized records reach PostgreSQL.

## Interview questions

### 1. Why did you need the forecast archive if the history endpoint returned 48 rows?

The response crossed a settlement-date boundary. On 15 January 2025 only 38 of those rows applied to the target. I merged the history with publications from the preceding 24 hours, grouped by delivery interval and selected the latest eligible national forecast per interval. All 48 intervals were covered on that sample. I track coverage separately so gaps cannot silently change the benchmark.

### 2. How do you avoid leakage when backfilling weather?

I store the forecast valid time, the nominal 48-hour offset and actual receipt time separately. The offset describes the forecast horizon. It does not establish the exact time a historical forecast was published. A late backfill cannot qualify solely from that offset. I need verified pre-cutoff captures or a clearly justified historical availability policy before including these values in backtests.

### 3. Why store timestamps in UTC if the market runs on London time?

Local time defines the settlement day and 09:00 cutoff. I compute each local midnight separately, convert to UTC and enumerate half hours. That produces unique keys on both sides of the repeated autumn hour and avoids inventing periods during the spring transition. I verified the 46- and 50-period cases against Elexon.

### 4. What happens if ingestion is retried or fails halfway through?

A snapshot's SHA-256 digest identifies its exact captured contents, including receipt times. PostgreSQL inserts the snapshot and readings in the same transaction. Replaying the same digest is a no-op. If a reading violates a constraint, the snapshot insert rolls back too. A fresh fetch has a new receipt time and preserves revisions separately.

### 5. How would you defend your weather aggregation?

I used fixed census populations and an explicit weighted mean over six cities. I require every city for every hour to keep weights stable. Greater London dominates the sample, and the geographic units differ. I retained each city so that later backtests can assess whether this index improves forecasts. I have no accuracy evidence yet.

## CV bullet

Built a Python and PostgreSQL ingestion pipeline for Great Britain electricity demand, combining Elexon forecast revisions with six-city weather forecasts and validating 144 half-hourly demand records across regular, spring and autumn settlement days with 25 automated tests.

## Suggested commit

`feat: ingest and validate GB demand, forecast revisions and weather snapshots`
