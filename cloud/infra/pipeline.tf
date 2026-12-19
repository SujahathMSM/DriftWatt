locals {
  jobs = ["build", "train", "batch"]
  env = {
    EXPECTED_COMMIT = var.revision
    DATA_SHA        = local.fingerprint
    BUCKET          = local.bucket
    REPOSITORY      = local.repository
    ML_ROLE         = aws_iam_role.lab["ml"].arn
  }
}
resource "aws_cloudwatch_log_group" "build" {
  for_each          = toset(local.jobs)
  name              = "/aws/codebuild/${local.name}-${each.key}"
  retention_in_days = 1
  depends_on        = [terraform_data.guard]
}
resource "aws_codebuild_project" "lab" {
  for_each               = toset(local.jobs)
  name                   = "${local.name}-${each.key}"
  service_role           = aws_iam_role.lab[each.key].arn
  build_timeout          = each.key == "build" ? 15 : 30
  queued_timeout         = 10
  concurrent_build_limit = 1
  artifacts { type = "CODEPIPELINE" }
  environment {
    compute_type    = "BUILD_GENERAL1_SMALL"
    image           = "aws/codebuild/standard:7.0"
    type            = "LINUX_CONTAINER"
    privileged_mode = each.key == "build"
    dynamic "environment_variable" {
      for_each = local.env
      content {
        name  = environment_variable.key
        value = environment_variable.value
      }
    }
  }
  source {
    type      = "CODEPIPELINE"
    buildspec = file("${path.module}/../${each.key}.yml")
  }
  logs_config {
    cloudwatch_logs {
      group_name = aws_cloudwatch_log_group.build[each.key].name
      status     = "ENABLED"
    }
  }
}

resource "aws_codepipeline" "lab" {
  name          = local.name
  pipeline_type = "V1"
  role_arn      = aws_iam_role.lab["pipeline"].arn
  artifact_store {
    location = aws_s3_bucket.lab.bucket
    type     = "S3"
  }
  stage {
    name = "Source"
    action {
      name             = "GitHub"
      namespace        = "Git"
      category         = "Source"
      owner            = "AWS"
      provider         = "CodeStarSourceConnection"
      version          = "1"
      output_artifacts = ["SourceZip"]
      configuration = {
        ConnectionArn        = data.aws_codestarconnections_connection.github.arn
        FullRepositoryId     = "SujahathMSM/DriftWatt"
        BranchName           = "main"
        DetectChanges        = "false"
        OutputArtifactFormat = "CODE_ZIP"
      }
    }
  }
  dynamic "stage" {
    for_each = ["build", "train", "review", "batch"]
    content {
      name = title(stage.value)
      dynamic "action" {
        for_each = stage.value == "review" ? [] : [stage.value]
        content {
          name            = title(action.value)
          namespace       = title(action.value)
          category        = "Build"
          owner           = "AWS"
          provider        = "CodeBuild"
          version         = "1"
          input_artifacts = ["SourceZip"]
          configuration = {
            ProjectName = aws_codebuild_project.lab[action.value].name
            EnvironmentVariables = jsonencode(concat(
              [{ name = "REVISION", value = "#{Git.CommitId}", type = "PLAINTEXT" }],
              action.value == "build" ? [] : [{ name = "IMAGE_URI", value = "#{Build.IMAGE_URI}", type = "PLAINTEXT" }],
              action.value == "batch" ? [{ name = "PACKAGE_ARN", value = "#{Train.PACKAGE_ARN}", type = "PLAINTEXT" }] : []
            ))
          }
        }
      }
      dynamic "action" {
        for_each = stage.value == "review" ? [1] : []
        content {
          name          = "ApproveOneBatch"
          category      = "Approval"
          owner         = "AWS"
          provider      = "Manual"
          version       = "1"
          configuration = { CustomData = "Review #{Git.CommitId}, #{Train.PACKAGE_ARN} and #{Train.SUMMARY}. Approve this model for one offline batch only." }
        }
      }
    }
  }
  depends_on = [aws_iam_role_policy.lab, aws_sagemaker_pipeline.lab, aws_s3_object.fold, aws_ecr_repository.lab]
}
