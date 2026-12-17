variable "name" {
  description = "Resource name prefix."
  type        = string
}

variable "kms_key_arn" {
  description = "Key used to encrypt the alert topic."
  type        = string
}

variable "alert_emails" {
  description = "Addresses that receive alarms. Each must confirm the subscription by email."
  type        = list(string)
  default     = []
}

variable "alb_arn_suffix" {
  description = "Load balancer ARN suffix."
  type        = string
}

variable "target_group_arn_suffix" {
  description = "Target group ARN suffix."
  type        = string
}

variable "ecs_cluster_name" {
  description = "ECS cluster name."
  type        = string
}

variable "ecs_cluster_arn" {
  description = "ECS cluster ARN (task failure events)."
  type        = string
}

variable "ecs_service_names" {
  description = "ECS services that get CPU and memory alarms."
  type        = list(string)
}

variable "db_instance_id" {
  description = "RDS instance identifier."
  type        = string
}

variable "db_free_storage_alarm_gb" {
  description = "Alarm when free database storage drops below this many gigabytes."
  type        = number
  default     = 5
}

variable "db_connections_alarm" {
  description = "Alarm when database connections exceed this number (about 80% of the instance limit)."
  type        = number
  default     = 70
}

variable "scheduler_lag_alarm_seconds" {
  description = "Alarm when the most overdue check is later than this (it should stay near the poll interval)."
  type        = number
  default     = 120
}

variable "no_checks_alarm_seconds" {
  description = "Alarm when no frequent monitor has been checked for this long."
  type        = number
  default     = 600
}

variable "container_insights" {
  description = "Also create the worker task-count alarm (needs Container Insights on the cluster)."
  type        = bool
  default     = false
}

variable "min_healthy_targets" {
  description = "Alarm when healthy API targets fall below this number (the minimum task count)."
  type        = number
}

variable "nat_gateway_ids" {
  description = "NAT gateways to watch for port exhaustion, keyed by availability zone (a map, so for_each keys are known at plan time)."
  type        = map(string)
  default     = {}
}
