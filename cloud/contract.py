"""Validate managed request shapes and CodeBuild shell syntax without making service calls."""

import io
import json
import subprocess
import sys
from pathlib import Path

import botocore.session
import yaml
from botocore import xform_name
from botocore.validate import validate_parameters

from cloud import control
from cloud.tests.test_cloud import BASE, ENV, Control


def resolve(arg):
    if isinstance(arg, list):
        return [resolve(item) for item in arg]
    if not isinstance(arg, dict):
        return arg
    if set(arg) == {"Get"}:
        return {
            "Parameters.ImageUri": ENV["IMAGE_URI"],
            "Parameters.DataSha": ENV["DATA_SHA"],
            "Parameters.Revision": ENV["REVISION"],
            "Steps.Train.ModelArtifacts.S3ModelArtifacts": "s3://example/ml/models/job/output/model.tar.gz",
            "Steps.Process.ProcessingOutputConfig.Outputs['train'].S3Output.S3Uri": "s3://example/ml/train",
            "Steps.Process.ProcessingOutputConfig.Outputs['validation'].S3Output.S3Uri": "s3://example/ml/validation",
        }[arg["Get"]]
    return {key: resolve(value) for key, value in arg.items()}


def main():
    session = botocore.session.get_session()
    sm = session.get_service_model("sagemaker")
    graph = json.loads((BASE / "infra/pipeline.json").read_bytes())
    prep, train, evaluate, gate = graph["Steps"]
    (register,) = gate["Arguments"]["IfSteps"]
    for job, op in [
        (prep, "CreateProcessingJob"),
        (train, "CreateTrainingJob"),
        (evaluate, "CreateProcessingJob"),
        (register, "CreateModelPackage"),
    ]:
        args = resolve(job["Arguments"])
        if op != "CreateModelPackage":
            args[op.removeprefix("Create") + "Name"] = "driftwatt-lab"
        validate_parameters(args, sm.operation_model(op).input_shape)
    case = Control()
    case.setUp()
    case.sm.start_pipeline_execution.return_value = {
        "PipelineExecutionArn": (
            "arn:aws:sagemaker:us-east-1:000000000000:pipeline/driftwatt-lab/execution/mock"
        )
    }
    case.s3.get_object.side_effect = [
        {
            "Body": io.BytesIO(
                json.dumps(
                    dict(
                        passed=1,
                        count=672,
                        mae=10,
                        weekly_mae=20,
                        lineage={"revision": ENV["REVISION"], "sha256": ENV["DATA_SHA"]},
                    )
                ).encode()
            )
        },
        {"Body": io.BytesIO(b"20000\n" * 48)},
    ]
    control.train(case.sm, case.s3, ENV)
    control.batch(case.sm, case.s3, ENV)
    total = 0
    for client, model in [(case.sm, sm), (case.s3, session.get_service_model("s3"))]:
        names = {xform_name(op): op for op in model.operation_names}
        for method, positional, kwargs in client.method_calls:
            if positional:
                raise ValueError(method)
            validate_parameters(kwargs, model.operation_model(names[method]).input_shape)
            total += 1
    print("Four compiled jobs and", total, "control requests validated")
    bash = str(Path(sys.argv[1])) if len(sys.argv) > 1 else "bash"
    for name in ["build", "train", "batch"]:
        doc = yaml.safe_load((BASE / f"{name}.yml").read_bytes())
        (script,) = doc["phases"]["build"]["commands"]
        if not script.startswith('set -euo pipefail\ntest "$REVISION" = "$EXPECTED_COMMIT"'):
            raise ValueError("Revision check must precede source execution")
        subprocess.run([bash, "-n"], input=script.encode(), check=True)
    print("Three CodeBuild scripts parsed successfully")


if __name__ == "__main__":
    main()
