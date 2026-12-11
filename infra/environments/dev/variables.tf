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

variable "run_migrations" {
  description = "Run database migrations during apply (the pipeline sets false for a rollback)."
  type        = bool
  default     = true
}
