variable "name" {
  description = "Resource name prefix, for example incivra-dev."
  type        = string
}

variable "deletion_window_in_days" {
  description = "Waiting period before a deleted key is destroyed (7 to 30)."
  type        = number
  default     = 30

  validation {
    condition     = var.deletion_window_in_days >= 7 && var.deletion_window_in_days <= 30
    error_message = "deletion_window_in_days must be between 7 and 30."
  }
}
