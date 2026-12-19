"""CodeBuild-only one-shot job control. No endpoints or recurring scheduling."""

import hashlib
import json
import math
import os
import re
import sys
import time
from pathlib import Path

NAME = "driftwatt-lab"
INSTANCE = "ml.m5.large"


def verify_source(env):
    if env["REVISION"] != env["EXPECTED_COMMIT"] or not re.fullmatch(
        "[a-f0-9]{40}", env["REVISION"]
    ):
        raise ValueError("Unreviewed source revision")
    if not re.fullmatch(re.escape(env["REPOSITORY"]) + "@sha256:[a-f0-9]{64}", env["IMAGE_URI"]):
        raise ValueError("A release digest from this repository is required")
    if not re.fullmatch("[a-f0-9]{64}", env["DATA_SHA"]):
        raise ValueError("Missing data identity")


def wait_for(describe, stop, success, seconds):
    deadline = time.monotonic() + seconds
    try:
        while time.monotonic() < deadline:
            status = describe()
            print(status, flush=True)
            if status == success:
                return
            if status in ("Failed", "Stopped", "Stopping"):
                raise RuntimeError(status)
            time.sleep(15)
        raise TimeoutError("Runtime allowance exceeded")
    except (TimeoutError, KeyboardInterrupt):
        stop()
        raise


def check_package(sm, env, arn):
    account_prefix = env["ML_ROLE"].split(":")[4]
    prefix = f"arn:aws:sagemaker:us-east-1:{account_prefix}:model-package/{NAME}/"
    if not re.fullmatch(re.escape(prefix) + "[1-9][0-9]*", arn):
        raise ValueError("Unexpected model package")
    record = sm.describe_model_package(ModelPackageName=arn)
    (container,) = record["InferenceSpecification"]["Containers"]
    if (
        record["ModelPackageStatus"] != "Completed"
        or record["ModelApprovalStatus"] != "PendingManualApproval"
        or container["Image"] != env["IMAGE_URI"]
        or not container["ModelDataUrl"].startswith(f"s3://{env['BUCKET']}/ml/models/")
    ):
        raise ValueError("Unexpected package status, image or model location")


def train(sm, s3, env):
    verify_source(env)
    bucket = env["BUCKET"]
    rev = env["REVISION"]
    # A second execution must never overwrite the first run's shared processing prefixes.
    s3.put_object(Bucket=bucket, Key="guard/training", Body=rev.encode(), IfNoneMatch="*")
    params = {"Revision": rev, "DataSha": env["DATA_SHA"], "ImageUri": env["IMAGE_URI"]}
    execution = sm.start_pipeline_execution(
        PipelineName=NAME,
        PipelineParameters=[{"Name": k, "Value": v} for k, v in params.items()],
        ClientRequestToken=hashlib.sha256(json.dumps(params).encode()).hexdigest(),
    )["PipelineExecutionArn"]
    print(execution, flush=True)
    args = {"PipelineExecutionArn": execution}
    wait_for(
        lambda: sm.describe_pipeline_execution(**args)["PipelineExecutionStatus"],
        lambda: sm.stop_pipeline_execution(**args),
        "Succeeded",
        22 * 60,
    )
    steps = sm.list_pipeline_execution_steps(**args)["PipelineExecutionSteps"]
    (arn,) = [
        s["Metadata"]["RegisterModel"]["Arn"]
        for s in steps
        if "RegisterModel" in s.get("Metadata", {}) and s["StepStatus"] == "Succeeded"
    ]
    check_package(sm, env, arn)
    report = json.loads(s3.get_object(Bucket=bucket, Key="ml/report/metrics.json")["Body"].read())
    if (
        report["passed"] != 1
        or report["count"] != 672
        or report["lineage"]["revision"] != rev
        or report["lineage"]["sha256"] != env["DATA_SHA"]
    ):
        raise ValueError("Evaluation does not match this execution")
    summary = f"Development MAE {report['mae']:.2f} MW vs weekly {report['weekly_mae']:.2f} MW"
    return arn, summary


def batch(sm, s3, env):
    verify_source(env)
    arn = env["PACKAGE_ARN"]
    check_package(sm, env, arn)
    sm.update_model_package(ModelPackageArn=arn, ModelApprovalStatus="Approved")
    sm.create_model(
        ModelName=NAME,
        ExecutionRoleArn=env["ML_ROLE"],
        PrimaryContainer={"ModelPackageName": arn},
        EnableNetworkIsolation=True,
    )
    prefix = f"s3://{env['BUCKET']}/ml"
    try:
        sm.create_transform_job(
            TransformJobName=NAME,
            ModelName=NAME,
            MaxConcurrentTransforms=1,
            MaxPayloadInMB=1,
            BatchStrategy="MultiRecord",
            ModelClientConfig={"InvocationsTimeoutInSeconds": 60, "InvocationsMaxRetries": 0},
            TransformInput={
                "DataSource": {
                    "S3DataSource": {"S3DataType": "S3Prefix", "S3Uri": prefix + "/batch/"}
                },
                "ContentType": "text/csv",
                "SplitType": "Line",
            },
            TransformOutput={
                "S3OutputPath": prefix + "/predictions/",
                "Accept": "text/csv",
                "AssembleWith": "Line",
            },
            TransformResources={"InstanceType": INSTANCE, "InstanceCount": 1},
        )
        args = {"TransformJobName": NAME}
        wait_for(
            lambda: sm.describe_transform_job(**args)["TransformJobStatus"],
            lambda: sm.stop_transform_job(**args),
            "Completed",
            12 * 60,
        )
        payload = s3.get_object(Bucket=env["BUCKET"], Key="ml/predictions/rows.csv.out")["Body"]
        values = list(map(float, payload.read().splitlines()))
        if len(values) != 48 or not all(math.isfinite(v) and v > 0 for v in values):
            raise ValueError("Invalid batch output")
        print("Verified 48 positive, finite predictions.")
    finally:
        sm.delete_model(ModelName=NAME)


if __name__ == "__main__":
    import boto3

    if not os.environ.get("CODEBUILD_BUILD_ID") or os.environ.get("AWS_REGION") != "us-east-1":
        raise SystemExit("Only run in the dedicated CodeBuild project")
    clients = boto3.client("sagemaker"), boto3.client("s3")
    if sys.argv[1] == "train":
        result = train(*clients, os.environ)
        Path("/tmp/driftwatt-result").write_text("\n".join(result) + "\n", encoding="ascii")
    elif sys.argv[1] == "batch":
        batch(*clients, os.environ)
    else:
        raise SystemExit("Unexpected action")
