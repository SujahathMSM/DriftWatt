"""Offline regression tests shared by CodeBuild and the public CI checkout."""

import io
import json
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from cloud import control
from cloud.image import job

BASE = Path(__file__).resolve().parents[1]
REPO = "000000000000.dkr.ecr.us-east-1.amazonaws.com/driftwatt-lab"
PACKAGE = "arn:aws:sagemaker:us-east-1:000000000000:model-package/driftwatt-lab/1"
ENV = {
    "IMAGE_URI": REPO + "@sha256:" + "b" * 64,
    "REPOSITORY": REPO,
    "REVISION": "a" * 40,
    "EXPECTED_COMMIT": "a" * 40,
    "DATA_SHA": "c" * 64,
    "ML_ROLE": "arn:aws:iam::000000000000:role/driftwatt-lab-ml",
    "BUCKET": "example",
    "PACKAGE_ARN": PACKAGE,
}


class Quality(unittest.TestCase):
    def test_policy(self):
        policy = {"bias": 10, "margin": 0.1, "latency_ms": 100}
        good = dict(mae=89, weekly_mae=100, bias=-1, latency_ms=1)
        self.assertEqual(job.accepted(good, policy), 1)
        for violation in (
            dict(mae=90),
            dict(bias=-11),
            dict(latency_ms=101),
            dict(mae=float("nan")),
        ):
            self.assertEqual(job.accepted(good | violation, policy), 0)

    def test_cutoff(self):
        from datetime import datetime

        stamp = datetime(2025, 1, 8, tzinfo=job.LONDON).timestamp()
        limit = stamp - 15 * 3600
        first = ["train", stamp, limit, limit, stamp + 1800, 23000, *([1] * 19)]
        for index, value, reason in [
            (3, limit + 1, "Late input"),
            (4, 1999999999, "Training label"),
            (1, stamp + 1800, "period"),
            (2, limit + 1, "cutoff"),
            (7, float("nan"), "features"),
            (5, -1, "target"),
            (3, limit, "Incomplete"),
        ]:
            row = first.copy()
            row[index] = value
            with self.assertRaisesRegex(ValueError, reason):
                job.split(dict(columns=job.COLUMNS, rows=[row]))

    def test_registration_only_on_success(self):
        graph = json.loads((BASE / "infra/pipeline.json").read_bytes())
        self.assertEqual(
            [s["Name"] for s in graph["Steps"]], ["Process", "Train", "Evaluate", "QualityGate"]
        )
        for step in graph["Steps"][:3]:
            args = step["Arguments"]
            self.assertEqual(args["StoppingCondition"]["MaxRuntimeInSeconds"], 300)
            cluster = args.get("ResourceConfig") or args["ProcessingResources"]["ClusterConfig"]
            self.assertEqual(
                (cluster["InstanceType"], cluster["InstanceCount"]), ("ml.m5.large", 1)
            )
            self.assertTrue(
                args.get("EnableNetworkIsolation")
                or args["NetworkConfig"]["EnableNetworkIsolation"]
            )
        gate = graph["Steps"][-1]["Arguments"]
        self.assertEqual(gate["ElseSteps"][0]["Type"], "Fail")
        self.assertEqual(gate["Conditions"][0]["RightValue"], 1)
        (register,) = gate["IfSteps"]
        self.assertEqual(register["Type"], "RegisterModel")
        self.assertEqual(register["Arguments"]["ModelApprovalStatus"], "PendingManualApproval")
        self.assertNotIn("Endpoint", json.dumps(graph))


class Control(unittest.TestCase):
    def setUp(self):
        self.sm = Mock()
        self.s3 = Mock()
        self.sm.describe_model_package.return_value = {
            "ModelPackageStatus": "Completed",
            "ModelApprovalStatus": "PendingManualApproval",
            "InferenceSpecification": {
                "Containers": [
                    {
                        "Image": ENV["IMAGE_URI"],
                        "ModelDataUrl": "s3://example/ml/models/job/output/model.tar.gz",
                    }
                ]
            },
        }
        self.sm.start_pipeline_execution.return_value = {"PipelineExecutionArn": "run"}
        self.sm.describe_pipeline_execution.return_value = {"PipelineExecutionStatus": "Succeeded"}
        self.sm.list_pipeline_execution_steps.return_value = {
            "PipelineExecutionSteps": [
                {"Metadata": {"RegisterModel": {"Arn": PACKAGE}}, "StepStatus": "Succeeded"}
            ]
        }
        self.sm.describe_transform_job.return_value = {"TransformJobStatus": "Completed"}

    def test_train_once(self):
        report = dict(
            passed=1,
            count=672,
            mae=79,
            weekly_mae=100,
            lineage={"revision": ENV["REVISION"], "sha256": ENV["DATA_SHA"]},
        )
        self.s3.get_object.return_value = {"Body": io.BytesIO(json.dumps(report).encode())}
        arn, _ = control.train(self.sm, self.s3, ENV)
        self.assertEqual(arn, PACKAGE)
        self.assertEqual(self.s3.put_object.call_args.kwargs["IfNoneMatch"], "*")
        self.sm.update_model_package.assert_not_called()
        self.sm.create_transform_job.assert_not_called()

    def test_duplicate_and_unreviewed(self):
        for override in [
            {"REVISION": "f" * 40},
            {"IMAGE_URI": REPO + ":latest"},
            {"DATA_SHA": "?"},
        ]:
            with self.assertRaises(ValueError):
                control.train(self.sm, self.s3, ENV | override)
        self.s3.put_object.assert_not_called()
        self.s3.put_object.side_effect = RuntimeError("Already launched")
        with self.assertRaises(RuntimeError):
            control.train(self.sm, self.s3, ENV)
        self.sm.start_pipeline_execution.assert_not_called()

    def test_failure_stops(self):
        self.sm.describe_pipeline_execution.return_value = {"PipelineExecutionStatus": "Failed"}
        with self.assertRaisesRegex(RuntimeError, "Failed"):
            control.train(self.sm, self.s3, ENV)
        self.sm.list_pipeline_execution_steps.assert_not_called()

    def test_wrong_registry_version(self):
        for override in [
            {"PACKAGE_ARN": PACKAGE.replace("/1", "/0")},
            {"IMAGE_URI": REPO + "@sha256:" + "c" * 64},
        ]:
            with self.assertRaises(ValueError):
                control.batch(self.sm, self.s3, ENV | override)
        self.sm.update_model_package.assert_not_called()
        self.sm.create_transform_job.assert_not_called()

    def test_batch_success(self):
        self.s3.get_object.return_value = {"Body": io.BytesIO(b"23000\n" * 48)}
        control.batch(self.sm, self.s3, ENV)
        self.sm.create_transform_job.assert_called_once()
        job_args = self.sm.create_transform_job.call_args.kwargs
        self.assertEqual(
            job_args["TransformResources"], dict(InstanceCount=1, InstanceType="ml.m5.large")
        )
        self.sm.delete_model.assert_called_once()
        self.sm.create_endpoint.assert_not_called()

    def test_batch_failure_cleanup(self):
        self.s3.get_object.return_value = {"Body": io.BytesIO(b"nan\n" * 48)}
        with self.assertRaisesRegex(ValueError, "Invalid batch"):
            control.batch(self.sm, self.s3, ENV)
        self.sm.delete_model.assert_called_once()

    def test_timeout_stops_job(self):
        with patch("cloud.control.time.monotonic", side_effect=[0, 3000]):
            with self.assertRaises(TimeoutError):
                control.batch(self.sm, self.s3, ENV)
        self.sm.stop_transform_job.assert_called_once()
        self.sm.delete_model.assert_called_once()
