# DriftWatt on AWS · Phase 8

**Status on 19 December 2026** · Rehearsed on Docker Desktop with AWS service calls disabled. The managed definition is compiled, and both Terraform roots passed offline tests. No AWS account, paid job, registry entry or alert was created. The daily Ubuntu forecast and its model gate are independent.

## What runs where

```mermaid
flowchart LR
    G[GitHub main] --> B[CodeBuild tests and CPU image]
    B --> E[Private ECR digest]
    E --> S[Start SageMaker and wait]
    F[Private development fold] --> P[Process]
    S --> P --> T[Train XGBoost] --> V[Evaluate]
    V --> C{Quality gate}
    C -->|Fail| X[Stop]
    C -->|Pass| R[Register pending model]
    R --> A{Manual approval}
    A -->|Approve| J[One batch transform]
    A -->|Reject| X
    J --> O[Check 48 predictions and delete model]
```

The [V1 delivery pipeline](../cloud/infra/pipeline.tf) uses an existing [GitHub CodeConnection](https://docs.aws.amazon.com/codepipeline/latest/userguide/action-reference-CodestarConnectionSource.html). Change detection is off. Creation can start the first run. Three separate CodeBuild roles handle the Docker build, the training wait and the approved batch. Only the build project needs privileged Docker. Terraform reads the reviewed buildspecs from disk, and the first command checks the GitHub commit ID before executing source code. The ECR tag is immutable. Downstream jobs receive its digest.

The [SageMaker graph](../cloud/pipeline.py) runs a custom XGBoost script. Processing checks the data hash, 19 columns, exact time grid, cutoffs, label availability and purged day. Training only sees its own channel. Evaluation checks lineage, positive finite output, the policy margin against weekly persistence, absolute bias and prediction time. Registration is pending human approval. A separate [controller](../cloud/control.py) verifies the exact package, image and evidence, submits one transform, checks the output and deletes the temporary model. No endpoint, public runner, scheduler or link to the production registry is configured.

## Local evidence

| Check | Result |
| --- | --- |
| Development data | 24,382 training rows through 30 May 2026. Purged 31 May. Scored 672 intervals from 1 to 14 June. Reserved 15 June as 48 unlabeled inputs. |
| Docker and LocalPipelineSession | Processing, training, evaluation and condition passed. XGBoost MAE 1,749.80 MW, weekly MAE 2,168.29 MW, mean signed error +287.93 MW. |
| Forced rejection | A disposable copy assigned each validation label its weekly prediction. Weekly MAE became zero. The named Reject step failed as expected. |
| Batch serving | In a network-isolated container, all 48 predictions matched individual requests. Wrong media type, malformed columns and non-finite input were rejected. |
| Managed contracts | The SDK validated four compiled job requests and 13 simulated control calls. All three buildspec shell scripts passed syntax checks. |
| Regression | Ten offline unit tests and five Terraform mock plans passed. No credentials used. |

This reuses a development fold that contributed to model selection. It measures implementation consistency. The [original holdout results](model_card.md) remain the evidence for model comparison. The cloud trial cannot promote a live model.

[Local Mode](https://docs.aws.amazon.com/sagemaker/latest/dg/pipelines-local-mode.html) normally still uses S3 and does not implement registry registration. The pinned v2 SDK provides LocalPipelineSession. Its v2 APIs carry a deprecation warning. The local adapter redirects object transfers to a temporary disk tree and uses dummy credentials with a loopback endpoint. Model registration is included only in the managed graph. The batch test replays the [HTTP contract](https://docs.aws.amazon.com/sagemaker/latest/dg/your-algorithms-batch-code.html) in Docker. Real IAM grants, CodeConnections, ECR uploads, managed jobs, email delivery, approval and cloud teardown remain unverified.

## Reproduce without AWS

Run from the repository root with Python 3.12, uv, Docker Compose and Terraform. Linux uses Bash. On Windows pass the path to Git Bash as the last argument to `cloud.contract`. The SDK lives in a separate locked environment. The first commands need neither the DVC data nor a signed-in account. Terraform initialization downloads the pinned provider. Tests use its mock implementation.

```powershell
uv sync --project cloud --locked
uv run --project cloud --locked python -m unittest discover -s cloud/tests
uv run --project cloud --locked python -m cloud.contract
uv run --project cloud --locked python cloud/pipeline.py compile
git diff --exit-code -- cloud/infra/pipeline.json
terraform -chdir=cloud/budget init -backend=false
terraform -chdir=cloud/budget validate
terraform -chdir=cloud/budget test
terraform -chdir=cloud/infra init -backend=false
terraform -chdir=cloud/infra validate
terraform -chdir=cloud/infra test
```

The Docker rehearsal needs the [development snapshot](reproduction.md). An exact replay needs the original DVC cache. The exporter reads the development manifest only. Raw inputs, models, local outputs and Terraform state stay outside Git.

```powershell
uv run --project ops --locked python cloud/export.py
docker build --platform linux/amd64 --provenance=false -t driftwatt-cloud:local cloud/image
uv run --project cloud --locked python cloud/pipeline.py local
uv run --project cloud --locked python cloud/batch_local.py
uv run --project cloud --locked python cloud/pipeline.py reject
```

Read `.runtime/cloud/latest.txt` to find the successful run. Inspect `ml/report/metrics.json` and `ml/predictions.csv` under that run. The negative test fails unless it reaches the explicit rejection step. The process removes its own exited Compose containers and network.

## Cost review for a future sandbox

The following illustration uses Northern Virginia rates checked on 19 December 2026, USD, before credits and tax. Recheck prices and quotas before any paid run.

| Item | Assumption | Estimate |
| --- | --- | ---: |
| [SageMaker regional price list](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonSageMaker/current/us-east-1/index.csv) | Two processing jobs, training and transform, five minutes each on one ml.m5.large at $0.115 per hour | $0.0383 |
| [CodeBuild](https://aws.amazon.com/codebuild/pricing/) | 25 total Linux small minutes, including waits, at $0.005 per minute | $0.1250 |
| [V1 CodePipeline](https://aws.amazon.com/codepipeline/pricing/) | New pipeline deleted within 30 days | $0.00 |
| [AWS Budgets](https://aws.amazon.com/aws-cost-management/aws-budgets/pricing/) | Monitoring and email notifications only | $0.00 |

Allow **about $0.20 for this example** including small short-lived [ECR](https://aws.amazon.com/ecr/pricing/), S3, log and volume usage. Actual provisioning, billed minutes, retries, unrelated account activity and retention can increase cost. Alerts lag usage and never impose a spending cap. CodeBuild timeouts are 15, 30 and 30 minutes. The three graph jobs each have a 300-second runtime setting. Training and transform polling request a stop at 22 and 12 minutes. A lost worker may leave a job running. Inspect AWS immediately after any interruption. A conditional S3 write guards the training launch against accidental repeats.

## Before any managed execution

1. Use an isolated account with temporary credentials, the intended account ID and a reviewed GitHub connection scoped to DriftWatt. Confirm capacity for one ml.m5.large in processing, training and batch transform, plus one Linux small build. Check the private fold and plan for data permissions. Keep the working directory and state private.
2. Review **teardown below first**. Set `TF_VAR_account_id` and `TF_VAR_alert_email` privately. Run `terraform -chdir=cloud/budget plan` and review it before `terraform -chdir=cloud/budget apply`. Verify both notifications in AWS Budgets. The monthly account-wide $1 budget alerts above $0.25 and $0.80. Wait for actual spend data. The workload fails closed if it is unavailable or already at least $0.25.
3. Set `TF_VAR_connection_name` and `TF_VAR_revision` to the available connection and the reviewed full main SHA. Confirm a clean checkout, matching SDK definition and current fold. The workload defaults to disabled. Only for an authorized paid run, review `terraform -chdir=cloud/infra plan -var=allow_one_run=true -out=lab.tfplan`. The saved plan is private. Applying it with `terraform -chdir=cloud/infra apply lab.tfplan` may immediately start CodePipeline. Do not start another execution.
4. Watch CodePipeline, SageMaker jobs and costs. Review the source, digest, ML pipeline execution, model package ARN and `ml/report/metrics.json` before manually approving the batch. Reject if any differ. Verify 48 rows at `ml/predictions/rows.csv.out` and save the evidence privately. Keep the existing k3s service unchanged.

## Teardown and billing verification

1. Stop active CodePipeline executions, CodeBuild builds, SageMaker pipelines and any child processing, training or transform jobs. Verify terminal status separately. A cancelled orchestrator may leave a child running.
2. Preserve only reviewed evidence. Remove a leftover temporary `driftwatt-lab` model if necessary. In Model Registry, remove only versions created by this run in the dedicated `driftwatt-lab` group before destroying the group. The bucket and ECR repository are dedicated and configured for deletion **including contents**.
3. From the same checkout, with the original variables and state, inspect and execute the workload destroy plan. Never reuse a saved creation plan for teardown.

```powershell
terraform -chdir=cloud/infra plan -destroy -out=destroy.tfplan
terraform -chdir=cloud/infra apply destroy.tfplan
terraform -chdir=cloud/infra state list
```

4. Require empty workload state. Check S3, ECR, model packages, models, endpoints, active jobs, build projects, pipelines, IAM roles and CloudWatch logs in the account. Check SageMaker-created log streams separately and remove only those from the trial. Preserve shared log groups and the existing GitHub connection. Retain budget monitoring until billing data settles. Check Bills or Cost Explorer again after delayed charges appear. Then review `terraform -chdir=cloud/budget plan -destroy` before `terraform -chdir=cloud/budget destroy` and verify empty budget state. No cloud cleanup or zero-balance claim is possible from a local rehearsal.

## Interview review

1. **Why separate the two pipelines?** CodePipeline owns source, delivery and human approval. SageMaker owns ML job dependencies, evaluation and the conditional registry step.
2. **How is leakage controlled?** Features use the original day-ahead cutoffs. Training labels must exist by the fold origin. The previous incomplete day is purged and batch rows carry no labels.
3. **What stops a bad release?** The condition fails closed on insufficient improvement, excessive bias or latency. A passing model still requires manual approval before batch inference.
4. **Why a batch job?** This is a bounded set of half-hour predictions. An always-on endpoint would add idle cost and operational exposure.
5. **What still needs real AWS?** Service grants, actual uploads, registry operations, approval handoff, billing and teardown require a sandbox execution.

**CV bullet** · Rehearsed a SageMaker XGBoost pipeline in Docker, verified rejection and 48 batch predictions, and validated Terraform plans for an approval-gated AWS CodePipeline using mock providers.
