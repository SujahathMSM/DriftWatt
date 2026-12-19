variable "connection_name" {
  type        = string
  description = "An existing, authorized GitHub CodeConnection for DriftWatt only."
}
variable "revision" {
  type = string
  validation {
    condition     = can(regex("^[0-9a-f]{40}$", var.revision))
    error_message = "Pin the reviewed full Git commit."
  }
}
variable "allow_one_run" {
  type    = bool
  default = false
}
variable "fold" {
  type    = string
  default = "../../.runtime/cloud/input/fold.json"
}

locals {
  name        = "driftwatt-lab"
  bucket      = "${local.name}-${var.account_id}-us-east-1"
  sm          = "arn:aws:sagemaker:us-east-1:${var.account_id}"
  logs        = "arn:aws:logs:us-east-1:${var.account_id}:log-group"
  repository  = "${var.account_id}.dkr.ecr.us-east-1.amazonaws.com/${local.name}"
  fingerprint = filesha256(var.fold)
}

data "aws_budgets_budget" "lab" {
  name = local.name
  lifecycle {
    postcondition {
      condition = (
        self.budget_type == "COST" && self.time_unit == "MONTHLY" && !self.budget_exceeded &&
        toset([for n in self.notification : n.threshold if n.notification_type == "ACTUAL" && n.threshold_type == "PERCENTAGE" && n.comparison_operator == "GREATER_THAN" && length(n.subscriber_email_addresses) > 0]) == toset([25, 80]) &&
        try(tonumber(self.calculated_spend[0].actual_spend[0].amount) < 0.25, false) &&
        tonumber(one(self.budget_limit).amount) == 1 && one(self.budget_limit).unit == "USD"
      )
      error_message = "Create the $1 monthly budget with both alerts first and check available headroom."
    }
  }
}
data "aws_codestarconnections_connection" "github" {
  name = var.connection_name
  lifecycle {
    postcondition {
      condition     = self.provider_type == "GitHub" && self.connection_status == "AVAILABLE"
      error_message = "An available GitHub connection is required."
    }
  }
}
resource "terraform_data" "guard" {
  input = [data.aws_budgets_budget.lab.arn, data.aws_codestarconnections_connection.github.arn]
  lifecycle {
    precondition {
      condition     = var.allow_one_run
      error_message = "Creating CodePipeline can start a paid run. Explicitly opt in only after review."
    }
  }
}

resource "aws_s3_bucket" "lab" {
  depends_on    = [terraform_data.guard]
  bucket        = local.bucket
  force_destroy = true
}
resource "aws_s3_bucket_public_access_block" "lab" {
  bucket                  = aws_s3_bucket.lab.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}
resource "aws_s3_bucket_server_side_encryption_configuration" "lab" {
  bucket = aws_s3_bucket.lab.id
  rule {
    apply_server_side_encryption_by_default { sse_algorithm = "AES256" }
  }
}
resource "aws_s3_bucket_policy" "tls" {
  bucket     = aws_s3_bucket.lab.id
  depends_on = [aws_s3_bucket_public_access_block.lab]
  policy = jsonencode({ Version = "2012-10-17", Statement = [{
    Effect    = "Deny", Principal = "*", Action = "s3:*",
    Resource  = [aws_s3_bucket.lab.arn, "${aws_s3_bucket.lab.arn}/*"],
    Condition = { Bool = { "aws:SecureTransport" = "false" } }
  }] })
}
resource "aws_s3_object" "fold" {
  bucket                 = aws_s3_bucket.lab.id
  key                    = "ml/input/fold.json"
  source                 = var.fold
  source_hash            = local.fingerprint
  server_side_encryption = "AES256"
  depends_on             = [aws_s3_bucket_policy.tls, aws_s3_bucket_server_side_encryption_configuration.lab]
}

resource "aws_ecr_repository" "lab" {
  depends_on           = [terraform_data.guard]
  name                 = local.name
  image_tag_mutability = "IMMUTABLE"
  force_delete         = true
}
resource "aws_sagemaker_model_package_group" "lab" {
  depends_on               = [terraform_data.guard]
  model_package_group_name = local.name
}
resource "aws_sagemaker_pipeline" "lab" {
  pipeline_name         = local.name
  pipeline_display_name = "DriftWatt"
  role_arn              = aws_iam_role.lab["flow"].arn
  pipeline_definition   = replace(file("${path.module}/pipeline.json"), "000000000000", var.account_id)
  depends_on            = [aws_sagemaker_model_package_group.lab, aws_iam_role_policy.lab]
}
