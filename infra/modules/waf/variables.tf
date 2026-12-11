variable "name" {
  description = "Web ACL name."
  type        = string
}

variable "alb_arn" {
  description = "Load balancer to protect."
  type        = string
}

variable "requests_per_5_minutes" {
  description = "Requests allowed per client IP in any 5-minute window before it is blocked."
  type        = number
  default     = 2000
}

variable "kms_key_arn" {
  description = "Key that encrypts the firewall log group."
  type        = string
}

variable "log_retention_days" {
  description = "Retention of firewall logs."
  type        = number
  default     = 30
}
