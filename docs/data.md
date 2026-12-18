# Data contract

A target is a Europe/London civil date. Its cutoff is 09:00 London time on the previous date. Convert each local midnight separately to UTC, then enumerate 30-minute intervals in UTC. This gives 46, 48 or 50 distinct settlement periods. An interval is identified by its UTC start. The autumn 01:30 occurs twice, with different offsets.

## Sources and clocks

| Series | Unit and frequency | Evidence used for available_at |
| --- | --- | --- |
| INDO | Average MW per settlement period | Elexon publishTime |
| NDF | Average MW per settlement period | Latest eligible publishTime for this interval |
| Named city | Hourly forecast at 2 m, °C | Successful retrieval time |
| weighted | Population-weighted forecast, °C | Latest contributing city retrieval |
| england-and-wales, scotland | Daily flag, 0 or 1 | Calendar retrieval time |

Every record carries valid_time, available_at and ingested_at in UTC. Never equate an archive download with evidence that the same value was accessible on the original forecast day. Elexon publication is the source-side timestamp. For an operational replay, also require local receipt in time. INDO for the target day is a label and arrives later.

### Demand

Consult the [Elexon OpenAPI specification](https://data.elexon.co.uk/swagger/v1/swagger.json) and [demand definitions](https://bmrs.elexon.co.uk/demand-forecast). Use initialDemandOutturn from /demand/outturn. The transmission-system measure has a different definition. A duplicate period, missing interval, nonpositive demand, naive timestamp or inconsistent period fails validation.

The national history call to /forecast/demand/day-ahead/history takes publishTime. One publication can cross midnight. For each interval, merge nationalDemand with demand from [the NDF archive](https://bmrs.elexon.co.uk/api-documentation/endpoint/datasets/NDF) for the 24 hours ending at the cutoff. Keep only national, non-null rows with the right date and publishTime at or before cutoff. Reject conflicting values with the same start and publication. A publication after cutoff is ineligible even if it improves the score. The unfiltered latest endpoint is for inspection only.

Gaps remain explicit in the coverage count. This bounded archive query can miss older publications during outages. Do not score a missing benchmark as zero. Report the matched set and coverage with any future comparison.

Contains BMRS data © Elexon Limited copyright and database right 2025–2026. [BMRS licence](https://www.elexon.co.uk/bsc/data/balancing-mechanism-reporting-agent/copyright-licence-bmrs-data/)

### Weather

[Weather data by Open-Meteo.com](https://open-meteo.com/) under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). See [Previous Runs](https://open-meteo.com/en/docs/previous-runs-api) and [free non-commercial terms](https://open-meteo.com/en/terms). Retain this credit and describe modifications when displaying results.

Fetch temperature_2m_previous_day2 in GMT, trim to the local date, require one finite value per city per hour, then compute sum(temperature × population) / sum(population). No observed weather, implicit imputation or substitution with another horizon. The source uses its default model selection, which may vary over time. Snapshots retain returned grid coordinates and query URLs.

| Sampling point | Approximate population | Source |
| --- | ---: | --- |
| Greater London | 8,799,800 | [GLA, Census 2021 first release](https://data.london.gov.uk/dataset/2021-census-first-release-2n1y8) |
| Birmingham | 1,144,900 | [ONS 2021](https://www.ons.gov.uk/visualisations/censusareachanges/E08000025) |
| Leeds | 812,000 | [ONS 2021](https://www.ons.gov.uk/visualisations/censusareachanges/E08000035) |
| Glasgow City | 620,700 | [NRS 2022 rounded estimates](https://www.scotlandscensus.gov.uk/2022-reports/scotlands-census-2022-rounded-population-estimates/) |
| Manchester | 551,900 | [ONS 2021](https://www.ons.gov.uk/visualisations/censusareachanges/E08000003) |
| Cardiff | 362,300 | [ONS 2021](https://www.ons.gov.uk/visualisations/censusareachanges/W06000015) |

These are fixed sample weights. Greater London alone represents about 72% of this index. Different administrative boundaries, census years and rural underrepresentation limit its use as a GB proxy. Retain individual cities for sensitivity checks. Approximate city-centre points are defined in src/driftwatt/sources.py.

nominal_at is valid_time minus 48 hours. A nominal lead does not establish publication latency or historical access. Both half hours use the forecast at the start of the UTC hour only when received by cutoff. Phase 2 excludes late weather and uses a separate public 2025 holiday schedule for historical flags. See the [validation strategy](validation_strategy.md).

### Bank holidays

The [GOV.UK bank holidays feed](https://www.api.gov.uk/gds/bank-holidays/) gives separate calendars for England and Wales, and Scotland. Exclude Northern Ireland. Reject missing years. Exceptional holidays may have been announced later, so preserve the retrieved calendar and verify announcement dates before historical feature use.

Contains public sector information licensed under the [Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/).

## Persistence

A raw file contains parsed provider JSON, request URLs, target, mode and per-request retrieval times. Its filename is the SHA-256 of this deterministic JSON encoding. The checksum detects altered contents. A new fetch creates a new vintage even when values match. Replay verifies the checksum and regenerates the corresponding normalized file. Raw captures survive validation failures for inspection.

PostgreSQL stores raw JSONB and readings together in one transaction. Snapshot identity prevents duplicate replay. A distinct capture of the same date is a separate snapshot. Always select the desired digest before querying observations. The local files and PostgreSQL are independent storage destinations. A failed database write can be retried from the raw file.
