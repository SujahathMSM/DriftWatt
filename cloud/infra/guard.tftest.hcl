mock_provider "aws" {
  mock_data "aws_budgets_budget" {
    defaults = {
      arn              = "arn:aws:budgets::000000000000:budget/driftwatt-lab"
      budget_type      = "COST"
      time_unit        = "MONTHLY"
      budget_limit     = [{ amount = "1.0", unit = "USD" }]
      budget_exceeded  = false
      calculated_spend = [{ actual_spend = [{ amount = "0", unit = "USD" }] }]
      notification = [for p in [25, 80] : {
        threshold                 = p, threshold_type = "PERCENTAGE", comparison_operator = "GREATER_THAN",
        notification_type         = "ACTUAL", subscriber_email_addresses = ["offline@example.invalid"],
        subscriber_sns_topic_arns = []
      }]
    }
  }
  mock_data "aws_codestarconnections_connection" {
    defaults = {
      arn               = "arn:aws:codeconnections:us-east-1:000000000000:connection/offline"
      provider_type     = "GitHub"
      connection_status = "AVAILABLE"
    }
  }
}
variables {
  account_id      = "000000000000"
  connection_name = "mock"
  revision        = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
  fold            = "pipeline.json"
}
run "refuse_implicit_spend" {
  command         = plan
  expect_failures = [terraform_data.guard]
}
run "rehearsal" {
  command = plan
  variables { allow_one_run = true }
  assert {
    condition     = aws_codepipeline.lab.pipeline_type == "V1" && [for s in aws_codepipeline.lab.stage : s.name] == ["Source", "Build", "Train", "Review", "Batch"]
    error_message = "Approval must separate training and inference."
  }
  assert {
    condition     = one(aws_codepipeline.lab.stage[0].action).configuration["DetectChanges"] == "false" && one(aws_codepipeline.lab.stage[3].action).provider == "Manual"
    error_message = "Disable triggers and require manual approval."
  }
  assert {
    condition     = alltrue([for name, p in aws_codebuild_project.lab : p.build_timeout <= 30 && p.concurrent_build_limit == 1 && p.environment[0].privileged_mode == (name == "build")])
    error_message = "Build permissions or timeouts changed."
  }
}
run "reject_disconnected_source" {
  command = plan
  variables { allow_one_run = true }
  override_data {
    target = data.aws_codestarconnections_connection.github
    values = { connection_status = "PENDING" }
  }
  expect_failures = [data.aws_codestarconnections_connection.github]
}
run "reject_exhausted_budget" {
  command = plan
  variables { allow_one_run = true }
  override_data {
    target = data.aws_budgets_budget.lab
    values = { budget_exceeded = true }
  }
  expect_failures = [data.aws_budgets_budget.lab]
}
