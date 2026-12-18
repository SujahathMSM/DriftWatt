# Reproduce DriftWatt

There are three ways to check this project. Choose the one that fits the evidence you have.

| Goal | Inputs | What it verifies |
| --- | --- | --- |
| Verify the software | Git checkout and installed dependencies | Synthetic inputs, cutoff rules, PostgreSQL transactions, API, promotion and deployment logic |
| Train a new experiment | Fresh checkout and public data access | End-to-end training with the current provider responses |
| Audit the recorded experiment | Original snapshots, fitted bundles and evaluation records | The exact inputs, model hashes, reported metrics and SHAP reconstruction |

## Clean checkout

Use an independent checkout without local data, environment files or model artifacts. Install Python 3.12, uv, Git and kubectl. The research and operations projects have separate locks. Run from the repository root.

```sh
uv sync --locked
uv sync --project ops --locked
uv run --project ops --locked ruff check .
uv run --project ops --locked ruff format --check .
uv run --project ops --locked mypy src
uv run --project ops --locked python scripts/audit_release.py
uv run --project ops --locked python -m pytest -q tests ops/tests -m "not postgres"
kubectl kustomize deployment/k3s
```

For full coverage on Windows with PostgreSQL 18 installed in the standard location, use a fresh process. The helper creates a temporary database on an available loopback port and tears it down when done.

```powershell
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\scripts\test-postgres.ps1 -Operations
```

On Linux, supply `DRIFTWATT_TEST_DSN` for a disposable PostgreSQL instance with schema creation rights, set `DRIFTWATT_COMMIT` to the current Git SHA and run `uv run --project ops --locked python -m pytest -q tests ops/tests`. Never use a live DSN for this test. The [workflow](../.github/workflows/verify.yml) shows the isolated Docker setup.

The test suite uses fixtures for data APIs. The PostgreSQL lifecycle test creates its own MLflow store and trains a real XGBoost challenger on synthetic data. The private deployment template can be rendered offline. Actual cluster admission, controller behavior and image pulls require a separate deployment.

## New experiment

Follow the [training sequence](training.md#reproduction) in a separate working directory. Providers may revise the historical inputs. Archive the new manifests before comparing scores. An inspected holdout remains exploratory for future model changes. The frozen research run used source revision `0e3e449b7ccf2868b25acb1be5e5bd5fb78e4b17` in the original development history. Standalone publication snapshots retain that identifier for lineage even when its original commit is absent.

## Exact replay with authorized data

The [DVC pointer](../data/snapshots/phase3.dvc) identifies 200 files totaling 85,709,681 bytes. DVC manages the snapshots only. Keep the matching `artifacts/phase3` and `data/processed/phase3` directories together in a private backup. Retain the original lockfile and the exact bytes of the training modules. Line-ending conversion can invalidate their hashes. The research MLflow database and its artifact directory require a separate backup.

Use a private filesystem path on an encrypted independent disk or mounted backup volume. The following commands use the existing DVC installation and store the path in ignored local configuration. Do not distribute the data cache with the public repository.

```sh
# On the source machine, with PRIVATE_STORE set to the protected directory
uv run --project ops --locked dvc remote add --local -d private "$PRIVATE_STORE"
uv run --project ops --locked dvc status
uv run --project ops --locked dvc push data/snapshots/phase3.dvc

# In a separate authorized checkout, with the same storage available
uv run --project ops --locked dvc remote add --local -d private "$PRIVATE_STORE"
uv run --project ops --locked dvc pull data/snapshots/phase3.dvc
uv run --project ops --locked dvc status
```

Restore the matching model and evaluation directories before the checks below. Stop on any mismatch. Never regenerate a freeze just to make verification pass.

```sh
uv run --locked python -c "from driftwatt.holdout import verify; verify()"
uv run --locked python scripts/audit_phase3.py
```

The release rehearsal used an isolated local store and an empty second cache. All 200 restored files matched their originals by relative path and SHA-256. The saved validation and holdout audits covered 2,688 and 4,370 periods respectively. No off-host remote has been configured. A same-machine round trip cannot establish recovery after disk loss.
