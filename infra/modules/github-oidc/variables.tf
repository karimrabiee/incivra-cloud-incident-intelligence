variable "name" {
  description = "Role name prefix, for example incivra-dev."
  type        = string
}

variable "environment" {
  description = "Environment tag value (dev or prod) that scopes key access."
  type        = string
}

variable "github_owner" {
  description = "GitHub user or organisation."
  type        = string
}

variable "github_repository" {
  description = "GitHub repository name."
  type        = string
}

variable "github_owner_id" {
  description = "Numeric ID of the GitHub owner (gh api repos/OWNER/REPO --jq .owner.id). Part of the immutable OIDC subject."
  type        = string
  validation {
    condition     = can(regex("^[0-9]+$", var.github_owner_id))
    error_message = "github_owner_id must be the numeric GitHub ID, not the user name."
  }
}

variable "github_repository_id" {
  description = "Numeric ID of the GitHub repository (gh api repos/OWNER/REPO --jq .id). Part of the immutable OIDC subject."
  type        = string
  validation {
    condition     = can(regex("^[0-9]+$", var.github_repository_id))
    error_message = "github_repository_id must be the numeric GitHub ID, not the repository name."
  }
}

variable "github_environment" {
  description = "GitHub Environment allowed to assume the deploy role (set required reviewers on it)."
  type        = string
}

variable "create_oidc_provider" {
  description = "Create the GitHub OIDC provider. Only one can exist per AWS account; set false when it already exists."
  type        = bool
  default     = true
}

variable "state_bucket" {
  description = "S3 bucket that holds the Terraform state."
  type        = string
}

variable "state_key_prefix" {
  description = "Key prefix of this environment's state in the bucket."
  type        = string
}

variable "state_kms_key_arn" {
  description = "Key that encrypts the state bucket."
  type        = string
}

variable "pin_workflow_ref" {
  description = "Also require the job_workflow_ref claim to be deploy.yml on main. Verify your AWS account accepts this condition key before enabling."
  type        = bool
  default     = false
}

variable "allow_pull_requests" {
  description = "Let pull requests assume the read-only plan role. true for dev, false for prod."
  type        = bool
  default     = false
}
