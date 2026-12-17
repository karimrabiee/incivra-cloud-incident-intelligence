# One-time setup, applied by a human administrator:
#   1. an encrypted, versioned S3 bucket for Terraform state (native locking)
#   2. the GitHub OIDC trust and the CI roles for dev and prod
# After this, the pipeline never needs a stored AWS key.

provider "aws" {
  region = var.region
  default_tags {
    tags = {
      Project   = "incivra"
      Component = "bootstrap"
      ManagedBy = "terraform"
      # "shared", not dev or prod: the CI roles manage keys by their Environment tag, and the
      # state key must belong to neither environment (see KmsNeverRetagOtherKeys).
      Environment = "shared"
    }
  }
}

data "aws_caller_identity" "current" {}

module "state_key" {
  source = "../modules/kms"
  name   = "incivra-tfstate"
}

locals {
  state_bucket = "incivra-tfstate-${data.aws_caller_identity.current.account_id}"
}

resource "aws_s3_bucket" "state" {
  bucket = local.state_bucket

  lifecycle {
    prevent_destroy = true
  }
}

resource "aws_s3_bucket_versioning" "state" {
  bucket = aws_s3_bucket.state.id
  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "state" {
  bucket = aws_s3_bucket.state.id
  rule {
    bucket_key_enabled = true
    apply_server_side_encryption_by_default {
      sse_algorithm     = "aws:kms"
      kms_master_key_id = module.state_key.key_arn
    }
  }
}

resource "aws_s3_bucket_public_access_block" "state" {
  bucket                  = aws_s3_bucket.state.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_lifecycle_configuration" "state" {
  bucket = aws_s3_bucket.state.id
  rule {
    id     = "expire-old-versions"
    status = "Enabled"
    filter {}
    noncurrent_version_expiration {
      noncurrent_days = 90
    }
    abort_incomplete_multipart_upload {
      days_after_initiation = 7
    }
  }
}

data "aws_iam_policy_document" "state" {
  statement {
    sid       = "DenyInsecureTransport"
    effect    = "Deny"
    actions   = ["s3:*"]
    resources = [aws_s3_bucket.state.arn, "${aws_s3_bucket.state.arn}/*"]
    principals {
      type        = "*"
      identifiers = ["*"]
    }
    condition {
      test     = "Bool"
      variable = "aws:SecureTransport"
      values   = ["false"]
    }
  }
}

resource "aws_s3_bucket_policy" "state" {
  bucket     = aws_s3_bucket.state.id
  policy     = data.aws_iam_policy_document.state.json
  depends_on = [aws_s3_bucket_public_access_block.state]
}

module "ci_dev" {
  source               = "../modules/github-oidc"
  name                 = "incivra-dev"
  environment          = "dev"
  github_owner         = var.github_owner
  github_repository    = var.github_repository
  github_owner_id      = var.github_owner_id
  github_repository_id = var.github_repository_id
  github_environment   = "dev"
  create_oidc_provider = var.create_oidc_provider
  state_bucket         = aws_s3_bucket.state.id
  state_key_prefix     = "dev/"
  state_kms_key_arn    = module.state_key.key_arn
  allow_pull_requests  = true
}

module "ci_prod" {
  source               = "../modules/github-oidc"
  name                 = "incivra-prod"
  environment          = "prod"
  github_owner         = var.github_owner
  github_repository    = var.github_repository
  github_owner_id      = var.github_owner_id
  github_repository_id = var.github_repository_id
  github_environment   = "production"
  create_oidc_provider = false
  state_bucket         = aws_s3_bucket.state.id
  state_key_prefix     = "prod/"
  state_kms_key_arn    = module.state_key.key_arn
  allow_pull_requests  = false

  depends_on = [module.ci_dev]
}
