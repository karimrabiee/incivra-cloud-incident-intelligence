variable "name" {
  description = "Resource name prefix, for example incivra-dev."
  type        = string
}

variable "vpc_id" {
  description = "VPC id."
  type        = string
}

variable "vpc_cidr" {
  description = "VPC address range (DNS egress rule)."
  type        = string
}

variable "public_subnet_ids" {
  description = "Subnets for the load balancer."
  type        = list(string)
}

variable "private_subnet_ids" {
  description = "Subnets for the tasks."
  type        = list(string)
}

variable "image" {
  description = "Full image reference including an immutable tag, for example 123456789012.dkr.ecr.eu-central-1.amazonaws.com/incivra:3f2a9c1."
  type        = string
}

variable "kms_key_arn" {
  description = "Key for logs and secrets."
  type        = string
}

variable "database_security_group_id" {
  description = "Security group of the database; this module opens port 5432 on it for the tasks."
  type        = string
}

variable "database_host" {
  description = "Database host name."
  type        = string
}

variable "database_port" {
  description = "Database port."
  type        = number
  default     = 5432
}

variable "database_name" {
  description = "Database name."
  type        = string
}

variable "database_owner_secret_arn" {
  description = "RDS-managed secret (JSON with username and password) of the database owner."
  type        = string
}

variable "database_app_user" {
  description = "Unprivileged database role used by the API and the worker."
  type        = string
}

variable "database_app_password_secret_arn" {
  description = "Secret holding the password of the unprivileged role."
  type        = string
}

variable "run_migrations" {
  description = "Run the database migration task during apply. Set false when rolling back to an older image (it would not know the newer schema)."
  type        = bool
  default     = true
}

variable "certificate_arn" {
  description = "ACM certificate for HTTPS. null = HTTP only (dev and demos); session cookies are then sent without the Secure flag."
  type        = string
  default     = null
}

variable "domain_name" {
  description = "Public host name served by the load balancer (added to the API host allow-list)."
  type        = string
  default     = null
}

variable "allowed_ports" {
  description = "Destination ports monitors may use. Also the only outbound ports the tasks may open."
  type        = list(number)
  default     = [80, 443]
}

variable "log_level" {
  description = "Application log level."
  type        = string
  default     = "INFO"
}

variable "log_retention_days" {
  description = "CloudWatch log retention."
  type        = number
  default     = 30
}

variable "api_cpu" {
  description = "Fargate CPU units for the API task."
  type        = number
  default     = 256
}

variable "api_memory" {
  description = "Fargate memory (MiB) for the API task."
  type        = number
  default     = 512
}

variable "api_min_count" {
  description = "Minimum API tasks. Use 2 or more for availability across zones."
  type        = number
  default     = 1
}

variable "api_max_count" {
  description = "Maximum API tasks when scaling out."
  type        = number
  default     = 4
}

variable "worker_cpu" {
  description = "Fargate CPU units for the worker task."
  type        = number
  default     = 512
}

variable "worker_memory" {
  description = "Fargate memory (MiB) for the worker task."
  type        = number
  default     = 1024
}

variable "worker_count" {
  description = "Worker tasks. More than one is safe (database leasing)."
  type        = number
  default     = 1
}

variable "worker_concurrency" {
  description = "Parallel checks per worker (INCIVRA_WORKER_CONCURRENCY). Size the database connection limit for count x (concurrency + 2)."
  type        = number
  default     = 20
}

variable "container_insights" {
  description = "Enable ECS Container Insights (extra CloudWatch cost, adds task count and CPU metrics)."
  type        = bool
  default     = false
}

variable "alb_deletion_protection" {
  description = "Protect the load balancer from deletion."
  type        = bool
  default     = true
}

variable "force_destroy_logs" {
  description = "Allow destroy to delete the load balancer log bucket even if it holds objects (dev only)."
  type        = bool
  default     = false
}

variable "secret_recovery_window_days" {
  description = "Recovery window of the secrets created here (0 = immediate delete; dev only)."
  type        = number
  default     = 7
}

variable "permissions_boundary_arn" {
  description = "Permissions boundary attached to the roles this module creates (required by the pipeline's IAM rights)."
  type        = string
  default     = null
}

variable "trusted_proxy_cidrs" {
  description = "Address ranges of the load balancer nodes. Only they may set X-Forwarded-For; the API then reports the real client address (used by login throttling)."
  type        = list(string)
}

variable "metrics_token_version" {
  description = "Increase this number to generate a new /metrics bearer token."
  type        = number
  default     = 1
}
