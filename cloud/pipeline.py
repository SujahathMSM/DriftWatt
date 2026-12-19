"""Build the same SageMaker graph offline for Docker and the Terraform-managed run."""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

# No real credentials or service calls are needed even when compiling the managed graph.
for key in list(os.environ):
    if key.startswith("AWS_"):
        del os.environ[key]
os.environ.update(
    AWS_EC2_METADATA_DISABLED="true",
    AWS_DEFAULT_REGION="us-east-1",
    AWS_ENDPOINT_URL="http://127.0.0.1:1",
    AWS_MAX_ATTEMPTS="1",
    AWS_ACCESS_KEY_ID="offline",
    AWS_SECRET_ACCESS_KEY="offline",
    AWS_CONFIG_FILE=os.devnull,
    AWS_SHARED_CREDENTIALS_FILE=os.devnull,
    SAGEMAKER_USER_CONFIG_OVERRIDE=os.devnull,
    AWS_SDK_UA_APP_ID="driftwatt-offline",
)

import boto3  # noqa: E402
from sagemaker.estimator import Estimator  # noqa: E402
from sagemaker.model import Model  # noqa: E402
from sagemaker.network import NetworkConfig  # noqa: E402
from sagemaker.processing import ProcessingInput, ProcessingOutput, Processor  # noqa: E402
from sagemaker.workflow.condition_step import ConditionStep  # noqa: E402
from sagemaker.workflow.conditions import ConditionEquals  # noqa: E402
from sagemaker.workflow.fail_step import FailStep  # noqa: E402
from sagemaker.workflow.functions import JsonGet  # noqa: E402
from sagemaker.workflow.model_step import ModelStep  # noqa: E402
from sagemaker.workflow.parameters import ParameterString  # noqa: E402
from sagemaker.workflow.pipeline import Pipeline  # noqa: E402
from sagemaker.workflow.pipeline_context import LocalPipelineSession, PipelineSession  # noqa: E402
from sagemaker.workflow.properties import PropertyFile  # noqa: E402
from sagemaker.workflow.steps import ProcessingStep, TrainingStep  # noqa: E402

ROOT = Path(".runtime/cloud").resolve()
IMAGE = "driftwatt-cloud:local"
ACCOUNT = "000000000000"
ROLE = f"arn:aws:iam::{ACCOUNT}:role/driftwatt-lab-ml"
BUCKET = f"driftwatt-lab-{ACCOUNT}-us-east-1"
GROUP = "driftwatt-lab"
INSTANCE = "ml.m5.large"


def graph(session, local):
    image = IMAGE if local else ParameterString(name="ImageUri")
    revision = ParameterString(name="Revision")
    digest = ParameterString(name="DataSha")
    prefix = f"s3://{BUCKET}/ml"
    common = dict(
        image_uri=image,
        role=ROLE,
        instance_count=1,
        instance_type="local" if local else INSTANCE,
        sagemaker_session=session,
    )
    path = "/opt/ml/processing"

    def process(name, inputs, outputs, report=None):
        job = Processor(
            **common,
            entrypoint=["python", "/opt/program/job.py", name.lower()],
            network_config=NetworkConfig(enable_network_isolation=True) if not local else None,
            volume_size_in_gb=5,
            max_runtime_in_seconds=300,
            env={"INPUT_SHA256": digest, "SOURCE_REVISION": revision},
        )
        return ProcessingStep(
            name=name,
            step_args=job.run(
                inputs=[
                    ProcessingInput(input_name=k, source=v, destination=f"{path}/{k}")
                    for k, v in inputs.items()
                ],
                outputs=[
                    ProcessingOutput(
                        output_name=k, source=f"{path}/{k}", destination=f"{prefix}/{k}"
                    )
                    for k in outputs
                ],
            ),
            property_files=[report] if report else None,
        )

    prep = process("Process", {"input": prefix + "/input/"}, ["train", "validation", "batch"])

    def output(key):
        return prep.properties.ProcessingOutputConfig.Outputs[key].S3Output.S3Uri

    estimator = Estimator(
        **common,
        volume_size=5,
        max_run=300,
        output_path=prefix + "/models",
        enable_network_isolation=not local,
        disable_profiler=True,
        debugger_hook_config=False,
        enable_sagemaker_metrics=False,
    )
    train = TrainingStep(name="Train", step_args=estimator.fit({"train": output("train")}))
    artifact = train.properties.ModelArtifacts.S3ModelArtifacts
    report = PropertyFile(name="Metrics", output_name="report", path="metrics.json")
    evaluation = process(
        "Evaluate", {"validation": output("validation"), "model": artifact}, ["report"], report
    )
    success = []
    if not local:
        model = Model(
            image_uri=image,
            role=ROLE,
            model_data=artifact,
            sagemaker_session=session,
            enable_network_isolation=True,
        )
        success.append(
            ModelStep(
                name="Register",
                step_args=model.register(
                    content_types=["text/csv"],
                    response_types=["text/csv"],
                    transform_instances=[INSTANCE],
                    model_package_group_name=GROUP,
                    approval_status="PendingManualApproval",
                ),
            )
        )
    gate = ConditionStep(
        name="QualityGate",
        conditions=[
            ConditionEquals(
                left=JsonGet(step_name=evaluation.name, property_file=report, json_path="passed"),
                right=1,
            )
        ],
        if_steps=success,
        else_steps=[FailStep(name="Reject", error_message="Candidate failed the development gate")],
    )
    return Pipeline(
        name=GROUP,
        pipeline_experiment_config=None,
        parameters=[revision, digest] + ([] if local else [image]),
        steps=[prep, train, evaluation, gate],
        sagemaker_session=session,
    )


def compile_graph():
    session = PipelineSession(boto_session=boto3.Session(), default_bucket=BUCKET)
    session.default_bucket = lambda: BUCKET
    definition = json.loads(graph(session, False).definition())
    definition.pop("PipelineExperimentConfig", None)
    return definition


class DiskSession(LocalPipelineSession):
    """Local Mode normally still transfers objects to S3. Limit it to one local directory."""

    def __init__(self, root, tmp):
        super().__init__(boto_session=boto3.Session(), default_bucket=BUCKET)
        self.root = root.resolve()
        self.config = {"local": {"container_root": tmp, "local_code": True}}

    def default_bucket(self):
        return BUCKET

    def location(self, bucket, key):
        path = (self.root / key.replace(chr(92), "/").strip("/")).resolve()
        if bucket != BUCKET or not path.is_relative_to(self.root / "ml"):
            raise ValueError("Unexpected storage path")
        return path

    def upload_data(self, path, bucket=None, key_prefix="data", **kwargs):
        target = self.location(bucket, key_prefix)
        shutil.copytree(path, target)
        return f"s3://{bucket}/{key_prefix}"

    def read_s3_file(self, bucket, key_prefix):
        return self.location(bucket, key_prefix).read_text(encoding="utf8")

    def download(self, bucket, prefix, working_dir, session):
        source = self.location(bucket, prefix)
        if source.is_file():
            shutil.copy2(source, working_dir)
        else:
            shutil.copytree(source, working_dir, dirs_exist_ok=True)


@contextmanager
def docker_workspace():
    """Clean up only SDK containers in this run and its newly created network."""
    with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
        try:
            yield tmp
        finally:
            for config in Path(tmp).glob("*/docker-compose.yaml"):
                project = config.parent.name
                args = ["--filter", "label=com.docker.compose.project=" + project]
                ids = subprocess.check_output(
                    [
                        "docker",
                        "ps",
                        "-aq",
                        *args,
                        "--filter",
                        "ancestor=" + IMAGE,
                        "--filter",
                        "status=exited",
                    ],
                    text=True,
                ).split()
                if ids:
                    subprocess.run(["docker", "container", "rm", *ids], check=True)
            for config in Path(tmp).glob("*/docker-compose.yaml"):
                projects = subprocess.check_output(
                    [
                        "docker",
                        "network",
                        "ls",
                        "--filter",
                        "label=com.docker.compose.project=" + config.parent.name,
                        "--format",
                        "{{.Name}}",
                    ],
                    text=True,
                ).split()
                if "sagemaker-local" in projects:
                    subprocess.run(["docker", "network", "rm", "sagemaker-local"], check=True)


def run(reject=False):
    source = ROOT / "input/fold.json"
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    if subprocess.check_output(["git", "status", "--porcelain", "--", "cloud", "ops/policy.json"]):
        revision += "-dirty"
    dest = Path(tempfile.mkdtemp(prefix="run-", dir=ROOT))
    print("Local outputs", dest, flush=True)
    with docker_workspace() as tmp:
        session = DiskSession(dest, tmp)
        staging = dest / "ml/input/fold.json"
        staging.parent.mkdir(parents=True)
        shutil.copyfile(source, staging)
        if reject:
            data = json.loads(staging.read_bytes())
            for row in data["rows"]:
                if row[0] == "validation":
                    row[5] = row[7]  # Synthetic perfect weekly reference, only in this copy.
            staging.write_bytes(json.dumps(data).encode())
            digest = hashlib.sha256(staging.read_bytes()).hexdigest()
        with patch("sagemaker.utils.download_folder", session.download):
            pipeline = graph(session, True)
            pipeline.create(role_arn=ROLE)
            run = pipeline.start(parameters={"Revision": revision, "DataSha": digest})
            print(run.describe())
            if reject:
                if run.describe()[
                    "PipelineExecutionStatus"
                ] != "Failed" or "Step 'Reject' failed" not in (run.failure_reason or ""):
                    raise RuntimeError("Rejection was not caused by the quality gate")
                print("Expected quality rejection verified")
                return
            if run.describe()["PipelineExecutionStatus"] != "Succeeded":
                raise RuntimeError("Local pipeline failed")
    report = json.loads((dest / "ml/report/metrics.json").read_bytes())
    if report["passed"] != 1 or report["lineage"]["sha256"] != digest:
        raise RuntimeError("Local evaluation failed")
    (ROOT / "latest.txt").write_text(dest.name, encoding="ascii")
    print(json.dumps(report))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["compile", "local", "reject"])
    mode = parser.parse_args().mode
    if mode == "compile":
        data = compile_graph()
        Path("cloud/infra/pipeline.json").write_text(
            json.dumps(data, sort_keys=True, indent=2) + "\n", encoding="utf8", newline="\n"
        )
    else:
        run(reject=mode == "reject")
