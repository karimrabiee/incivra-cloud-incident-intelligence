variable "region" {
  description = "AWS region for the state bucket and the platform."
  type        = string
  default     = "eu-central-1"
}

variable "github_owner" {
  description = "GitHub user or organisation that owns the repository."
  type        = string
}

variable "github_repository" {
  description = "GitHub repository name, for example incivra-cloud-incident-intelligence."
  type        = string
}

variable "github_owner_id" {
  description = "Numeric ID of the GitHub owner: gh api repos/OWNER/REPO --jq .owner.id"
  type        = string
  # Checked here as well as in the module, so a wrong value fails at the variable the operator typed.
  validation {
    condition     = can(regex("^[0-9]+$", var.github_owner_id))
    error_message = "github_owner_id must be the numeric GitHub ID, not the user name."
  }
}

variable "github_repository_id" {
  description = "Numeric ID of the GitHub repository: gh api repos/OWNER/REPO --jq .id"
  type        = string
  validation {
    condition     = can(regex("^[0-9]+$", var.github_repository_id))
    error_message = "github_repository_id must be the numeric GitHub ID, not the repository name."
  }
}

variable "create_oidc_provider" {
  description = "Create the GitHub OIDC provider (false if the account already has one)."
  type        = bool
  default     = true
}
