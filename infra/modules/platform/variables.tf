variable "project" {
  description = "Project name used as the prefix of every resource."
  type        = string
  default     = "incivra"
}

variable "environment" {
  description = "Environment name (dev or prod)."
  type        = string

  validation {
    condition     = contains(["dev", "prod"], var.environment)
    error_message = "environment must be dev or prod."
  }
}

variable "production_safeguards" {
  description = "true = deletion protection, final snapshots, long recovery windows, strict preconditions. false = everything can be destroyed quickly."
  type        = bool
}

variable "image_tag" {
  description = "Immutable image tag to deploy (the git commit SHA)."
  type        = string

  validation {
    condition     = can(regex("^[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}$", var.image_tag)) && var.image_tag != "latest"
    error_message = "image_tag must be a specific immutable tag (letters, digits, _ . -; at most 128 characters), never latest."
  }
}

variable "run_migrations" {
  description = "Run database migrations during apply. The pipeline sets false for a rollback to an older image."
  type        = bool
  default     = true
}

variable "vpc_cidr" {
  description = "VPC address range (/16)."
  type        = string
  default     = "10.20.0.0/16"
}

variable "single_nat_gateway" {
  description = "One shared NAT gateway (cheaper) instead of one per zone."
  type        = bool
}

variable "certificate_arn" {
  description = "ACM certificate in the same region. null = HTTP only (dev)."
  type        = string
  default     = null
}

variable "domain_name" {
  description = "Public host name that points at the load balancer."
  type        = string
  default     = null
}

variable "allowed_ports" {
  description = "Ports monitors may target; also the only outbound ports of the tasks."
  type        = list(number)
  default     = [80, 443]
}

variable "db_instance_class" {
  description = "RDS instance class."
  type        = string
}

variable "db_multi_az" {
  description = "Run a standby database in a second zone."
  type        = bool
}

variable "db_backup_retention_days" {
  description = "Automated backup retention (1 to 35)."
  type        = number
}

variable "api_min_count" {
  description = "Minimum API tasks."
  type        = number
}

variable "api_max_count" {
  description = "Maximum API tasks."
  type        = number
}

variable "worker_count" {
  description = "Worker tasks."
  type        = number
  default     = 1
}

variable "container_insights" {
  description = "ECS Container Insights (extra cost; enables the worker liveness alarm)."
  type        = bool
}

variable "enable_waf" {
  description = "Attach a web application firewall to the load balancer (extra cost)."
  type        = bool
}

variable "alert_emails" {
  description = "Alarm recipients."
  type        = list(string)
  default     = []
}

variable "log_retention_days" {
  description = "CloudWatch log retention."
  type        = number
  default     = 30
}

variable "worker_concurrency" {
  description = "Parallel checks per worker. Keep workers x (concurrency + 7) well below the database connection limit."
  type        = number
}

variable "db_connections_alarm" {
  description = "Alarm when database connections exceed this number (about 80% of the instance limit)."
  type        = number
}
