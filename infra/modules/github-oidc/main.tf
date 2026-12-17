# GitHub Actions signs in with a short-lived OpenID Connect token; no AWS keys are stored.
#
#   plan role    - read-only on AWS and on the state. Used for the plan that a human reviews before
#                  a deployment (workflow runs on main) and, for dev only, for pull requests.
#   deploy role  - approved GitHub Environment only: pushes images and applies Terraform,
#                  limited by resource name prefix, region and PassRole conditions
#
# Create these roles from the bootstrap stack (applied by a human administrator), never from
# the stack the pipeline applies, so the pipeline cannot change its own permissions.

data "aws_caller_identity" "current" {}
data "aws_region" "current" {}

locals {
  account_id = data.aws_caller_identity.current.account_id
  region     = data.aws_region.current.region
  repo       = "${var.github_owner}/${var.github_repository}"
  # The repository uses GitHub's immutable subject claims: the token's "sub" carries the numeric
  # owner and repository IDs, so a deleted and re-created repository with the same name cannot
  # match. Check the format with: gh api repos/OWNER/REPO/actions/oidc/customization/sub
  repo_sub  = "repo:${var.github_owner}@${var.github_owner_id}/${var.github_repository}@${var.github_repository_id}"
  provider  = var.create_oidc_provider ? aws_iam_openid_connect_provider.github[0].arn : "arn:aws:iam::${local.account_id}:oidc-provider/token.actions.githubusercontent.com"
  state_arn = "arn:aws:s3:::${var.state_bucket}"

  other_environments = [for e in ["dev", "prod"] : e if e != var.environment]

}

resource "aws_iam_openid_connect_provider" "github" {
  count          = var.create_oidc_provider ? 1 : 0
  url            = "https://token.actions.githubusercontent.com"
  client_id_list = ["sts.amazonaws.com"]
}

# --- trust policies ---------------------------------------------------------------------

data "aws_iam_policy_document" "trust_plan" {
  # The plan that a reviewer reads before a deployment runs from main.
  statement {
    actions = ["sts:AssumeRoleWithWebIdentity"]
    principals {
      type        = "Federated"
      identifiers = [local.provider]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:sub"
      values   = ["${local.repo_sub}:ref:refs/heads/main"]
    }
  }

  # Pull requests: dev only. A pull request runs the workflow file from its own branch, so
  # whoever can open one could read this role's view of the environment (including the secrets
  # Terraform refreshes). Never enable this for production.
  dynamic "statement" {
    for_each = var.allow_pull_requests ? [1] : []
    content {
      actions = ["sts:AssumeRoleWithWebIdentity"]
      principals {
        type        = "Federated"
        identifiers = [local.provider]
      }
      condition {
        test     = "StringEquals"
        variable = "token.actions.githubusercontent.com:aud"
        values   = ["sts.amazonaws.com"]
      }
      condition {
        test     = "StringEquals"
        variable = "token.actions.githubusercontent.com:sub"
        values   = ["${local.repo_sub}:pull_request"]
      }
    }
  }
}

data "aws_iam_policy_document" "trust_deploy" {
  #checkov:skip=CKV_AWS_358:false positive, the check cannot parse the immutable subject repo:OWNER@ID/REPO@ID; sub is StringEquals with no wildcard
  statement {
    actions = ["sts:AssumeRoleWithWebIdentity"]
    principals {
      type        = "Federated"
      identifiers = [local.provider]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:sub"
      values   = ["${local.repo_sub}:environment:${var.github_environment}"]
    }
    # Optional extra pin: only the deploy workflow on main. Also set "deployment branches: main"
    # on the GitHub Environment, which gives the same guarantee without relying on this claim.
    dynamic "condition" {
      for_each = var.pin_workflow_ref ? [1] : []
      content {
        test     = "StringEquals"
        variable = "token.actions.githubusercontent.com:job_workflow_ref"
        values   = ["${local.repo}/.github/workflows/deploy.yml@refs/heads/main"]
      }
    }
  }
}

# --- plan role ----------------------------------------------------------------------------

resource "aws_iam_role" "plan" {
  name                 = "${var.name}-ci-plan"
  assume_role_policy   = data.aws_iam_policy_document.trust_plan.json
  max_session_duration = 3600
}

resource "aws_iam_role_policy_attachment" "plan_read" {
  role       = aws_iam_role.plan.name
  policy_arn = "arn:aws:iam::aws:policy/ReadOnlyAccess"
}

# Plans only read the state (run them with -lock=false); they never write or lock it.
data "aws_iam_policy_document" "state_read" {
  statement {
    sid       = "ListStateBucket"
    actions   = ["s3:ListBucket"]
    resources = [local.state_arn]
  }
  statement {
    sid       = "ReadState"
    actions   = ["s3:GetObject"]
    resources = ["${local.state_arn}/${var.state_key_prefix}*"]
  }
  statement {
    sid       = "UseStateKey"
    actions   = ["kms:Decrypt"]
    resources = [var.state_kms_key_arn]
  }
}

data "aws_iam_policy_document" "state_access" {
  statement {
    sid       = "ListStateBucket"
    actions   = ["s3:ListBucket"]
    resources = [local.state_arn]
  }
  statement {
    sid       = "ReadWriteStateAndLock"
    actions   = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"]
    resources = ["${local.state_arn}/${var.state_key_prefix}*"]
  }
  statement {
    sid       = "UseStateKey"
    actions   = ["kms:Decrypt", "kms:GenerateDataKey"]
    resources = [var.state_kms_key_arn]
  }
}

data "aws_iam_policy_document" "plan_refresh" {
  statement {
    sid       = "ReadSecretsTerraformTracks"
    actions   = ["secretsmanager:GetSecretValue"]
    resources = ["arn:aws:secretsmanager:${local.region}:${local.account_id}:secret:${var.name}/*"]
  }
  # The ephemeral aws_secretsmanager_random_password resources (app and database modules) are
  # opened during every plan. GetRandomPassword only returns random characters: it reads and
  # stores nothing, and it has no resource type, so "*" is the only possible resource.
  # https://docs.aws.amazon.com/service-authorization/latest/reference/list_awssecretsmanager.html
  statement {
    sid       = "GenerateRandomPasswords"
    actions   = ["secretsmanager:GetRandomPassword"]
    resources = ["*"]
  }
  statement {
    sid       = "DecryptWithThisEnvironmentKey"
    actions   = ["kms:Decrypt"]
    resources = ["*"]
    condition {
      test     = "StringEquals"
      variable = "aws:ResourceTag/Environment"
      values   = [var.environment]
    }
  }
}

resource "aws_iam_role_policy" "plan_refresh" {
  name   = "refresh-secrets"
  role   = aws_iam_role.plan.id
  policy = data.aws_iam_policy_document.plan_refresh.json
}

resource "aws_iam_role_policy" "plan_state" {
  name   = "terraform-state-read"
  role   = aws_iam_role.plan.id
  policy = data.aws_iam_policy_document.state_read.json
}

# --- deploy role --------------------------------------------------------------------------

resource "aws_iam_role" "deploy" {
  name                 = "${var.name}-ci-deploy"
  assume_role_policy   = data.aws_iam_policy_document.trust_deploy.json
  max_session_duration = 3600
}

# IAM, ECR, secrets, S3 and KMS are scoped to this environment (names and tags), so the dev role
# cannot touch prod secrets, images, keys or the state bucket. EC2, ECS, RDS, ELB and the like
# cannot be limited by tag at creation time; the Deny below blocks changing resources tagged for
# another environment. Separate AWS accounts per environment is the stronger boundary.
data "aws_iam_policy_document" "deploy" {
  # Services Terraform manages here. Most cannot be limited by ARN at creation time, so the
  # region is the boundary for these.
  statement {
    sid = "ManageInfrastructureInRegion"
    actions = [
      "ec2:*", "ecs:*", "elasticloadbalancing:*", "rds:*", "logs:*", "cloudwatch:*",
      "sns:*", "application-autoscaling:*", "wafv2:*", "events:*",
    ]
    resources = ["*"]
    condition {
      test     = "StringEquals"
      variable = "aws:RequestedRegion"
      values   = [local.region]
    }
  }

  statement {
    sid       = "EcrAuthToken"
    actions   = ["ecr:GetAuthorizationToken"]
    resources = ["*"]
  }
  statement {
    sid       = "EcrRepository"
    actions   = ["ecr:*"]
    resources = ["arn:aws:ecr:${local.region}:${local.account_id}:repository/${var.name}"]
  }

  statement {
    sid       = "Secrets"
    actions   = ["secretsmanager:*"]
    resources = ["arn:aws:secretsmanager:${local.region}:${local.account_id}:secret:${var.name}/*"]
  }

  # Same reason as in plan_refresh: the ephemeral password resources call it on every plan and apply.
  statement {
    sid       = "GenerateRandomPasswords"
    actions   = ["secretsmanager:GetRandomPassword"]
    resources = ["*"]
  }

  # RDS creates and rotates the database owner's password secret itself ("rds!db-..."); the
  # pipeline may only look at it, never read the value.
  statement {
    sid       = "SeeRdsManagedSecrets"
    actions   = ["secretsmanager:DescribeSecret"]
    resources = ["arn:aws:secretsmanager:${local.region}:${local.account_id}:secret:rds!db-*"]
  }

  # With manage_master_user_password, RDS creates that secret with the caller's permissions, so the
  # role that calls CreateDBInstance needs CreateSecret and TagResource on it. A plan cannot show
  # this gap: it only appears in the middle of an apply.
  # https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/rds-secrets-manager.html#rds-secrets-manager-permissions
  statement {
    sid       = "RdsCreatesItsManagedSecret"
    actions   = ["secretsmanager:CreateSecret", "secretsmanager:TagResource"]
    resources = ["arn:aws:secretsmanager:${local.region}:${local.account_id}:secret:rds!db-*"]
  }

  # The same page: RDS also describes the AWS managed key alias/aws/secretsmanager for the caller.
  # That key carries no Environment tag, so KmsManageOwnKey cannot cover it, and the first dev
  # apply failed with KMSKeyNotAccessibleFault (CloudTrail: kms:DescribeKey AccessDenied, invoked
  # by rds.amazonaws.com). DescribeKey returns key metadata only, never key material.
  statement {
    sid       = "DescribeKeysForRds"
    actions   = ["kms:DescribeKey"]
    resources = ["*"]
  }

  statement {
    sid       = "LogBucket"
    actions   = ["s3:*"]
    resources = ["arn:aws:s3:::${var.name}-alb-logs-*", "arn:aws:s3:::${var.name}-alb-logs-*/*"]
  }

  # Keys: created with the environment tag, and managed or used only while they carry it.
  # The state key and the other environment's key do not, so they stay out of reach.
  statement {
    sid       = "KmsCreate"
    actions   = ["kms:CreateKey", "kms:ListAliases", "kms:ListKeys"]
    resources = ["*"]
  }
  statement {
    sid       = "KmsTagOnCreate"
    actions   = ["kms:TagResource"]
    resources = ["*"]
    condition {
      test     = "StringEquals"
      variable = "aws:RequestTag/Environment"
      values   = [var.environment]
    }
  }
  statement {
    sid = "KmsManageOwnKey"
    actions = [
      "kms:Describe*", "kms:Get*", "kms:List*", "kms:Encrypt", "kms:Decrypt", "kms:ReEncrypt*",
      "kms:GenerateDataKey*", "kms:CreateGrant", "kms:RevokeGrant", "kms:EnableKeyRotation",
      "kms:PutKeyPolicy", "kms:ScheduleKeyDeletion", "kms:CancelKeyDeletion",
      "kms:TagResource", "kms:UntagResource", "kms:UpdateKeyDescription",
      "kms:CreateAlias", "kms:UpdateAlias", "kms:DeleteAlias", # alias actions also need the key itself
    ]
    resources = ["*"]
    condition {
      test     = "StringEquals"
      variable = "aws:ResourceTag/Environment"
      values   = [var.environment]
    }
  }
  statement {
    sid       = "KmsAlias"
    actions   = ["kms:CreateAlias", "kms:DeleteAlias", "kms:UpdateAlias"]
    resources = ["arn:aws:kms:${local.region}:${local.account_id}:alias/${var.name}"]
  }

  # IAM: only the two roles the platform needs, by exact name, and only with the permissions
  # boundary below. The CI roles (this module) are not in the list, so the pipeline cannot
  # change its own rights, and the boundary caps whatever it grants to the workload roles.
  statement {
    sid     = "CreateWorkloadRolesWithBoundary"
    actions = ["iam:CreateRole"]
    resources = [
      "arn:aws:iam::${local.account_id}:role/${var.name}-ecs-execution",
      "arn:aws:iam::${local.account_id}:role/${var.name}-vpc-flow-logs",
    ]
    condition {
      test     = "StringEquals"
      variable = "iam:PermissionsBoundary"
      values   = [aws_iam_policy.workload_boundary.arn]
    }
  }
  statement {
    sid = "ManageWorkloadRoles"
    actions = [
      "iam:DeleteRole", "iam:GetRole", "iam:UpdateRole", "iam:TagRole", "iam:UntagRole", "iam:ListRoleTags",
      "iam:PutRolePolicy", "iam:GetRolePolicy", "iam:DeleteRolePolicy", "iam:DetachRolePolicy",
      "iam:ListRolePolicies", "iam:ListAttachedRolePolicies", "iam:ListInstanceProfilesForRole",
    ]
    resources = [
      "arn:aws:iam::${local.account_id}:role/${var.name}-ecs-execution",
      "arn:aws:iam::${local.account_id}:role/${var.name}-vpc-flow-logs",
    ]
  }
  statement {
    sid       = "AttachOnlyTheEcsExecutionPolicy"
    actions   = ["iam:AttachRolePolicy"]
    resources = ["arn:aws:iam::${local.account_id}:role/${var.name}-ecs-execution"]
    condition {
      test     = "ArnEquals"
      variable = "iam:PolicyARN"
      values   = ["arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy"]
    }
  }
  statement {
    sid     = "PassRolesToTheirServices"
    actions = ["iam:PassRole"]
    resources = [
      "arn:aws:iam::${local.account_id}:role/${var.name}-ecs-execution",
      "arn:aws:iam::${local.account_id}:role/${var.name}-vpc-flow-logs",
    ]
    condition {
      test     = "StringEquals"
      variable = "iam:PassedToService"
      values   = ["ecs-tasks.amazonaws.com", "vpc-flow-logs.amazonaws.com"]
    }
  }
  statement {
    sid       = "ServiceLinkedRoles"
    actions   = ["iam:CreateServiceLinkedRole"]
    resources = ["arn:aws:iam::${local.account_id}:role/aws-service-role/*"]
  }
  statement {
    sid       = "ReadManagedPolicies"
    actions   = ["iam:GetPolicy", "iam:GetPolicyVersion"]
    resources = ["arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy", aws_iam_policy.workload_boundary.arn]
  }
  statement {
    sid    = "NeverChangeOtherEnvironments"
    effect = "Deny"
    actions = [
      "rds:Delete*", "rds:Modify*", "rds:Reboot*", "ecs:Delete*", "ecs:Update*", "ecs:Stop*",
      "elasticloadbalancing:Delete*", "elasticloadbalancing:Modify*", "ec2:Delete*", "ec2:Terminate*",
    ]
    resources = ["*"]
    condition {
      test     = "StringEquals"
      variable = "aws:ResourceTag/Environment"
      values   = local.other_environments
    }
  }
  # Tags decide which keys this role may manage (KmsManageOwnKey), so changing a tag would change
  # who owns a key. Tagging is allowed only on keys that carry no Environment tag yet (a key being
  # created) or this environment's tag. The bootstrap tags the state key "shared" for this reason.
  statement {
    sid       = "KmsNeverRetagOtherKeys"
    effect    = "Deny"
    actions   = ["kms:TagResource", "kms:UntagResource"]
    resources = ["*"]
    condition {
      test     = "Null"
      variable = "aws:ResourceTag/Environment"
      values   = ["false"]
    }
    condition {
      test     = "StringNotEquals"
      variable = "aws:ResourceTag/Environment"
      values   = [var.environment]
    }
  }
  # The state key: use it, never manage it, whatever its tags say.
  statement {
    sid         = "StateKeyUseOnly"
    effect      = "Deny"
    not_actions = ["kms:Decrypt", "kms:GenerateDataKey", "kms:DescribeKey"]
    resources   = [var.state_kms_key_arn]
  }
  statement {
    sid       = "NeverChangeTheBoundary"
    effect    = "Deny"
    actions   = ["iam:PutRolePermissionsBoundary", "iam:DeleteRolePermissionsBoundary", "iam:UpdateAssumeRolePolicy"]
    resources = ["*"]
  }
}

# Upper limit for the roles the pipeline creates: log writing, reading this environment's
# secrets, decrypting with this environment's key, pulling images. Nothing else, whatever
# policy is attached to those roles later.
data "aws_iam_policy_document" "workload_boundary" {
  statement {
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents", "logs:DescribeLogStreams"]
    resources = ["arn:aws:logs:${local.region}:${local.account_id}:log-group:*"]
  }
  statement {
    actions = ["secretsmanager:GetSecretValue"]
    resources = [
      "arn:aws:secretsmanager:${local.region}:${local.account_id}:secret:${var.name}/*",
      # The database owner's password, created by RDS. Its encryption key is this
      # environment's key, and the kms:Decrypt rule below keeps other environments out.
      "arn:aws:secretsmanager:${local.region}:${local.account_id}:secret:rds!db-*",
    ]
  }
  statement {
    actions   = ["kms:Decrypt"]
    resources = ["*"]
    condition {
      test     = "StringEquals"
      variable = "aws:ResourceTag/Environment"
      values   = [var.environment]
    }
  }
  statement {
    actions = [
      "ecr:GetAuthorizationToken", "ecr:BatchCheckLayerAvailability",
      "ecr:GetDownloadUrlForLayer", "ecr:BatchGetImage",
    ]
    resources = ["*"]
  }
}

resource "aws_iam_policy" "workload_boundary" {
  name        = "${var.name}-workload-boundary"
  description = "Permissions boundary for the roles the ${var.name} pipeline creates"
  policy      = data.aws_iam_policy_document.workload_boundary.json
}

resource "aws_iam_role_policy" "deploy" {
  name   = "deploy"
  role   = aws_iam_role.deploy.id
  policy = data.aws_iam_policy_document.deploy.json
}

resource "aws_iam_role_policy" "deploy_state" {
  name   = "terraform-state"
  role   = aws_iam_role.deploy.id
  policy = data.aws_iam_policy_document.state_access.json
}
