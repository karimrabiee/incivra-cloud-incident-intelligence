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
}

variable "github_repository_id" {
  description = "Numeric ID of the GitHub repository: gh api repos/OWNER/REPO --jq .id"
  type        = string
}

variable "create_oidc_provider" {
  description = "Create the GitHub OIDC provider (false if the account already has one)."
  type        = bool
  default     = true
}
