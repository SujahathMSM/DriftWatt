# Release and rollback

GitHub Actions builds and smoke-tests the API and worker. The [first publication](https://github.com/SujahathMSM/DriftWatt/actions/runs/50344270267) pushed both images to GHCR. A separate [reviewed deployment commit](https://github.com/SujahathMSM/DriftWatt/commit/37ba2fb1caf9c38fd78db94ba6cd876d5c680e76) selects both digests. Argo CD Core reads the release overlay over outbound HTTPS. Argo Rollouts manages the API canary. The model gate controls a separate release decision.

**Trust boundary.** Publishing images does not switch the running containers. The reviewed overlay selects the release. Once automated sync is enabled, a change to the desired state on main can deploy before the push workflow finishes. Run verification on the proposed change and protect main before accepting external contributions. Never run untrusted workflows on the home node.

```mermaid
flowchart TD
    A["Pull request or push to main"] --> V["Lint, type check, audit and test with PostgreSQL"]
    B["Manual run on main with publish selected"] --> V
    V --> C{"Explicit publication?"}
    C -->|No| D["Build and smoke-test both images"]
    C -->|Yes| E["Build and smoke-test with release permissions"]
    E --> F["Push SHA tags and record GHCR digests"]
    F --> G["Review pinned Kustomize overlay"]
    G --> H["Argo CD pulls approved Git state"]
    H --> I["Argo Rollouts checks preview readiness"]
    I -->|Pass| J["Advance 25% to 50% to full release"]
    I -->|Fail| K["Abort and restore the last good image pins"]
```

## Before sharing a branch

1. Inspect the staged files and run `git diff --cached --check`. Run `uv run --project ops --locked python scripts/audit_release.py` on a complete checkout. The scanner checks reachable commits, commit messages and the index for sensitive paths, common credential formats and private addresses. It never prints matched values. Review images visually. A pattern scan can miss unusual credentials.
2. Use `--public` to also require GitHub noreply addresses in author and committer metadata. Check the exact branch that will be shared. Changing a future Git identity leaves existing commits intact. Keep original research history private when using a standalone publication snapshot. Never publish all branches by default.
3. Run the [clean checks](reproduction.md), review evidence and confirm data permissions. Keep credentials in local configuration or the cluster. Raw captures, model binaries, databases and the DVC cache are excluded. If a credential ever enters history, revoke it and review all affected history before sharing.
4. Confirm the destination and visibility separately. No code license has been selected. Review licensing before granting reuse rights. Data credits are in the [README](../README.md#data-credits).

## Release procedure

1. The [workflow](../.github/workflows/verify.yml) uses hosted Linux runners and pins GitHub Actions to full commit IDs. Ordinary pushes and pull requests lack package write permissions. The image smoke test starts the worker offline with `--help` and queries API liveness with a read-only filesystem. This leaves readiness to the PostgreSQL integration tests.
2. After reviewing a green main build, run the workflow manually on main and select **Publish both smoke-tested images**. Only that job receives package write permission. Check that both image pushes succeeded and read the two SHA-256 digests from the job summary. If either fails, keep the old pair.
3. In a clean release checkout, set `REPOSITORY` to the actual GitHub owner/repository and the two digest variables to the published `sha256:…` values. Prepare a reviewable release with the following Linux shell commands.

```bash
uv run --project ops --locked python scripts/prepare_gitops.py "$REPOSITORY" \
  --api "$API_DIGEST" --worker "$WORKER_DIGEST" --automated
kubectl kustomize deployment/release
git status --short
```

4. Review the generated application and overlay, including first-time untracked files. The generator replaces only these two generated files. Verify the correct account, package visibility, pull credentials, namespace, storage, database roles, remaining rollout capacity and backups. The private base keeps its preloaded tags. The overlay pins every application container and backup init container by digest.
5. Before the first handoff, follow [cluster bootstrap](operations.md#gitops-release-procedure). The generator defaults to manual sync when the flag is omitted. For subsequent releases, confirm the intended pins and the successful checks before merging the overlay. Argo CD watches the release path and its base, not the bootstrap Application or AppProject objects. Review and apply changes to those two objects separately.
6. Check both analysis runs, four ready API pods, all five persistent volume identities, one immutable forecast and the seven active schedules. If a regression occurs, revert the image pins in Git. Publishing another tag alone leaves the desired digests unchanged.

## Model promotion is independent of the API rollout

```mermaid
flowchart TD
    A["Monthly, error or drift trigger"] --> B{"Enough new data?"}
    B -->|No| C["Record wait or rejection"]
    B -->|Yes| D["Fit XGBoost, purge a day and compare on 14 fresh days"]
    D --> E{"Error gain, bias, latency, clock and integrity checks pass?"}
    E -->|No| C
    E -->|Yes| F["Register, reload and compare predictions"]
    F -->|Mismatch| C
    F -->|Match| G["Record active version in PostgreSQL"]
    G --> H["Use for future forecasts"]
    H -->|Operator rollback| I["Restore prior release for future jobs"]
```

See the [thresholds and rollback commands](operations.md#lineage-and-promotion). A readiness probe tests application availability. Forecast accuracy requires later outturns.
