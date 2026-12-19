locals {
  services     = { pipeline = "codepipeline", build = "codebuild", train = "codebuild", batch = "codebuild", flow = "sagemaker", ml = "sagemaker" }
  bucket_arn   = "arn:aws:s3:::${local.bucket}"
  repo_arn     = "arn:aws:ecr:us-east-1:${var.account_id}:repository/${local.name}"
  pipeline_arn = "${local.sm}:pipeline/${local.name}"
  versions     = "${local.sm}:model-package/${local.name}/*"
  group        = "${local.sm}:model-package-group/${local.name}"
  pass = {
    Effect    = "Allow", Action = ["iam:PassRole"], Resource = aws_iam_role.lab["ml"].arn
    Condition = { StringEquals = { "iam:PassedToService" = "sagemaker.amazonaws.com" } }
  }
  bucket_read = {
    Effect = "Allow", Action = ["s3:GetBucketLocation", "s3:GetBucketVersioning", "s3:GetBucketAcl", "s3:ListBucket"], Resource = local.bucket_arn
  }
  artifact_read = {
    Effect = "Allow", Action = ["s3:GetObject", "s3:GetObjectVersion"], Resource = "${local.bucket_arn}/${local.name}/*"
  }
  auth = { Effect = "Allow", Action = ["ecr:GetAuthorizationToken"], Resource = "*" }
  pull = { Effect = "Allow", Action = ["ecr:BatchCheckLayerAvailability", "ecr:GetDownloadUrlForLayer", "ecr:BatchGetImage"], Resource = local.repo_arn }
  jobs_logs = { for job in local.jobs : job => {
    Effect   = "Allow", Action = ["logs:CreateLogStream", "logs:PutLogEvents"],
    Resource = "${local.logs}:/aws/codebuild/${local.name}-${job}:*"
  } }
  perms = {
    pipeline = [
      local.bucket_read, local.artifact_read,
      { Effect = "Allow", Action = ["s3:PutObject"], Resource = "${local.bucket_arn}/${local.name}/*" },
      { Effect = "Allow", Action = ["codestar-connections:UseConnection", "codeconnections:UseConnection"], Resource = data.aws_codestarconnections_connection.github.arn },
      { Effect = "Allow", Action = ["codebuild:StartBuild", "codebuild:BatchGetBuilds"], Resource = [for p in aws_codebuild_project.lab : p.arn] }
    ]
    build = [
      local.bucket_read, local.artifact_read, local.jobs_logs.build, local.auth, local.pull,
      { Effect = "Allow", Action = ["ecr:InitiateLayerUpload", "ecr:UploadLayerPart", "ecr:CompleteLayerUpload", "ecr:PutImage", "ecr:DescribeImages"], Resource = local.repo_arn }
    ]
    train = [
      local.bucket_read, local.artifact_read, local.jobs_logs.train,
      { Effect = "Allow", Action = ["s3:PutObject"], Resource = "${local.bucket_arn}/guard/training" },
      { Effect = "Allow", Action = ["s3:GetObject"], Resource = "${local.bucket_arn}/ml/report/metrics.json" },
      { Effect = "Allow", Action = ["sagemaker:StartPipelineExecution", "sagemaker:DescribePipelineExecution", "sagemaker:ListPipelineExecutionSteps", "sagemaker:StopPipelineExecution"], Resource = [local.pipeline_arn, "${local.pipeline_arn}/execution/*"] },
      { Effect = "Allow", Action = ["sagemaker:DescribeModelPackage"], Resource = local.versions }
    ]
    batch = [
      local.bucket_read, local.artifact_read, local.jobs_logs.batch, local.pass,
      { Effect = "Allow", Action = ["s3:GetObject"], Resource = "${local.bucket_arn}/ml/predictions/*" },
      { Effect = "Allow", Action = ["sagemaker:DescribeModelPackage", "sagemaker:UpdateModelPackage"], Resource = local.versions },
      { Effect = "Allow", Action = ["sagemaker:CreateModel", "sagemaker:DescribeModel", "sagemaker:DeleteModel", "sagemaker:CreateTransformJob", "sagemaker:DescribeTransformJob", "sagemaker:StopTransformJob"], Resource = ["${local.sm}:model/${local.name}", "${local.sm}:transform-job/${local.name}"] }
    ]
    flow = [
      local.pass, local.bucket_read, local.auth, local.pull,
      { Effect = "Allow", Action = ["s3:GetObject"], Resource = "${local.bucket_arn}/ml/*" },
      { Effect = "Allow", Action = ["sagemaker:CreateProcessingJob", "sagemaker:CreateTrainingJob", "sagemaker:DescribeProcessingJob", "sagemaker:DescribeTrainingJob", "sagemaker:StopProcessingJob", "sagemaker:StopTrainingJob", "sagemaker:AddTags"], Resource = ["${local.sm}:processing-job/pipelines-*", "${local.sm}:training-job/pipelines-*", local.versions] },
      { Effect = "Allow", Action = ["sagemaker:CreateModelPackage", "sagemaker:DescribeModelPackage", "sagemaker:DescribeModelPackageGroup"], Resource = [local.versions, local.group] },
    ]
    ml = [
      { Effect = "Allow", Action = ["sagemaker:DescribeModelPackage"], Resource = local.versions },
      local.bucket_read, local.auth, local.pull,
      { Effect = "Allow", Action = ["s3:GetObject", "s3:GetObjectVersion", "s3:PutObject", "s3:AbortMultipartUpload"], Resource = "${local.bucket_arn}/ml/*" },
      { Effect = "Allow", Action = ["logs:CreateLogGroup", "logs:CreateLogStream", "logs:PutLogEvents", "logs:DescribeLogStreams"], Resource = "${local.logs}:/aws/sagemaker/*" },
      { Effect = "Allow", Action = ["cloudwatch:PutMetricData"], Resource = "*", Condition = { StringLike = { "cloudwatch:namespace" = ["AWS/SageMaker", "/aws/sagemaker/*"] } } }
    ]
  }
}
resource "aws_iam_role" "lab" {
  depends_on = [terraform_data.guard]
  for_each   = local.services
  name       = "${local.name}-${each.key}"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [merge({ Effect = "Allow", Action = "sts:AssumeRole", Principal = { Service = "${each.value}.amazonaws.com" } },
      each.value == "codebuild" ? { Condition = { ArnEquals = { "aws:SourceArn" = "arn:aws:codebuild:us-east-1:${var.account_id}:project/${local.name}-${each.key}" } } } : {}
    )]
  })
}
resource "aws_iam_role_policy" "lab" {
  for_each = local.services
  name     = local.name
  role     = aws_iam_role.lab[each.key].id
  policy   = jsonencode({ Version = "2012-10-17", Statement = local.perms[each.key] })
}
