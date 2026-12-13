variable "region" {
  description = "AWS region."
  type        = string
  default     = "eu-central-1"
}

variable "image_tag" {
  description = "Immutable image tag to deploy (git commit SHA)."
  type        = string
}

variable "alert_emails" {
  description = "Addresses that receive alarms."
  type        = list(string)
  default     = []
}

variable "certificate_arn" {
  description = "ACM certificate for the public host name (same region)."
  type        = string

  validation {
    condition     = startswith(var.certificate_arn, "arn:aws:acm:")
    error_message = "certificate_arn must be an ACM certificate ARN."
  }
}

variable "domain_name" {
  description = "Public host name, for example incivra.example.com."
  type        = string

  validation {
    condition     = length(var.domain_name) > 3 && !startswith(var.domain_name, "http")
    error_message = "domain_name must be a bare host name such as incivra.example.com."
  }
}

variable "run_migrations" {
  description = "Run database migrations during apply (the pipeline sets false for a rollback)."
  type        = bool
  default     = true
}
