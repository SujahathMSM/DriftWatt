# DriftWatt progress

Updated 19 December 2026 in Sri Lanka. The private k3s deployment and isolated canary rollback passed. Thirty consecutive scored days remain open.

## Release preparation

- The private base targets the imported Ubuntu images. The [release workflow](docs/release.md) builds on pull requests and main pushes. Publishing requires a manual run on main. The GitOps overlay uses the resulting digests.
- See the [demo](docs/demo.md) for the architecture walkthrough, research registry, synthetic dashboard and API. The [replay guide](docs/reproduction.md) separates clean-checkout tests from exact historical reproduction.
- Keep secrets, raw captures, artifacts and backups out of Git. The current trial uses local infrastructure. AWS remains a separate cost and teardown review.

## Phase 8 · Local AWS rehearsal

- [Runbook and results](docs/aws.md) cover the Docker replay, one-shot pipeline, cost assumptions, failure cases and teardown. The 672-row development fold produced MAE of 1,749.80 MW against weekly persistence at 2,168.29 MW. The rejection drill and 48 batch predictions passed.
- Ten unit tests, five Terraform mock plans, four job definitions and thirteen control request shapes passed. A real budget, CodeConnection, registry version, managed batch, permissions and final billing checks still require a separately approved account run. No AWS resources were created.

## Operations and QA

- Phase 4 completed locally. DVC pinned 200 files. MLflow versions 1 and 2 are research models, version 3 is quarantined. Policy calibration uses the four existing development windows. Weekly is the initial live incumbent.
- Phase 5 verified locally and on hosted Linux runners. Both images were published to GHCR with source SHA tags and pinned by manifest digest.
- Phase 6 deployed directly to single-node k3s. Argo Rollouts aborted an isolated candidate at 25%. Four stable replicas recovered and the live revision stayed unchanged. Argo CD Core now reads the public GitOps overlay. The cross-image rollback rehearsal passed.
- Phase 7 runs on Ubuntu. Windows stopped cleanly before activating the seven London schedules. The rollback template stays suspended. Seven alert rules loaded. The 31-day simulated lifecycle is separate from live evidence.
- The 09:00 London CronJob on 18 December produced the first live weekly forecast. Verified all 48 slots for 19 December through the API and matched the full record after a disposable database restore. No live score is available yet.
- [QA results](docs/qa.md) and [operator commands](docs/operations.md) cover verification, backup, restart and deployment. The root lock and frozen modeling files are unchanged. See [interview notes](docs/phase-4-7-review.md).

## Phase 3 completed

- Extended development history through August 2026. Added 2026 holiday availability. Excluded unverified weather consistently from the 19-column model projection.
- Ran six Optuna trials each for Ridge, XGBoost and PyTorch on four expanding windows. Selected PyTorch by validation MAE of 1,726.58 MW. Refit the three configurations on 28,798 periods and verified artifact reloads before test acquisition.
- Evaluated the reserved 91 days once after freezing selection. All 4,370 periods had an eligible NDF. Test MAE in MW was 721.65 for NDF, 1,645.06 for XGBoost, 1,694.84 for Ridge, 1,695.21 for PyTorch and 2,002.81 for weekly persistence.
- Do not promote PyTorch. Rare DST flags caused extreme sensitivity during the repeated hour. No model is approved. Keep the evaluated quarter out of future selection, tuning and promotion.
- Verified 60 tests, Ruff, mypy, lock consistency, model reloads, holdout integrity, scores and per-period TreeSHAP additivity.
- Local weights and freeze metadata live under artifacts/phase3. Preserve data/snapshots/phase3 and data/processed/phase3. Run `uv run --locked python scripts/audit_phase3.py` to check the saved evaluation.
- [Model card](docs/model_card.md) · [Results](docs/phase-3-results.md) · [Protocol](docs/training.md) · [Interview review](docs/phase-3-review.md)

## Phase 2 completed

- Pinned 60 development dates from 2025. Verified 9,818 normalized readings. Evaluated 32 rolling origins across 1,536 periods, including both clock changes.
- Matched INDO by London time at target minus two and seven days. Added regional holidays, local calendar, weather availability checks and a weekly baseline.
- Recorded NDF coverage of 1,498 periods. Matched MAE was 2,105.48 MW for weekly persistence and 745.97 MW for NDF. All 38 gaps were on 15 July. See the [review and interview questions](docs/phase-2-review.md).
- Verified all 51 tests including PostgreSQL, Ruff, mypy, lockfile consistency and identical report hashes on two replays. Cross-checked metrics and NDF selection independently against raw data.
- Preserved the untouched final test from 1 September through 30 November 2026. Training followed in Phase 3.
- [Validation design and replay instructions](docs/validation_strategy.md) cover clock changes, revision selection, feature cutoffs and the development sample.

## Phase 1 completed

- Initialized local Git on main and a locked Python 3.12 project with uv.
- Implemented Elexon outturn, current and historical day-ahead clients plus the publication archive.
- Added Open-Meteo Previous Runs and GOV.UK regional bank holidays.
- Added UTC settlement grids, Pandera demand checks, weather validation and population aggregation.
- Added SHA-256 snapshots, offline replay and transactional PostgreSQL persistence.
- Verified Ruff, mypy and 25 tests including rollback on a duplicate row. Replayed a real snapshot twice in isolated PostgreSQL 18 and confirmed 266 readings after both passes.
- Recorded [data definitions](docs/data.md) and [interview review](docs/phase-1-review.md).

## Live API sample checks

| Target | INDO periods | History alone on target | Eligible NDF after merge | Weighted hours |
| --- | ---: | ---: | ---: | ---: |
| 2025-01-15 | 48 | 38 | 48 | 24 |
| 2025-03-30 | 46 | 38 | 46 | 23 |
| 2025-10-26 | 50 | 38 | 50 | 25 |
| 2026-12-18 | Inputs only | 38 | 48 | 24 |

The four snapshots are in ignored local storage. All were collected after the applicable cutoff. None proves pre-cutoff weather availability. The last capture checked future target data availability on 17 December after 09:00 London time. These samples predate the modeling work.

## Decisions and open issues

- Use UTC instants for keys and Europe/London dates for the market. The cutoff is 09:00 on D for all of D+1. Flag clock adjustments independently for both lags.
- Store weather nominal lead separately from evidence of access. None of the historical weather captures qualified for strict training. Collect pre-cutoff snapshots or verify archived delivery evidence. Pinned holiday schedules cover 2025 and 2026.
- Keep all six cities. Greater London dominates the provisional index. Assess this limitation in rolling-origin validation.
- The NDF archive search is bounded to one day. Track coverage during outages.
- Keep final test data separate from Optuna tuning and later promotion windows. Derive thresholds from backtests. Separate application rollout from model promotion.
- Delivery uses outbound Argo CD pulls from k3s. No public self-hosted runner. No paid resources. Verify AWS pricing, alerts and teardown before provisioning. SageMaker model registration requires managed-mode verification.

## Next

Check the first score from 00:45 London on 20 December, then track at least 30 consecutive scored targets. Verify a populated restore on independent storage. Review licensing before granting reuse rights. Keep the managed AWS run paused for review. The local checks are complete.
