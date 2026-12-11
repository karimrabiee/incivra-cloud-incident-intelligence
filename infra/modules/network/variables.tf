variable "name" {
  description = "Resource name prefix."
  type        = string
}

variable "vpc_cidr" {
  description = "VPC address range. Must be a /16 so the /24 subnets below fit."
  type        = string
  default     = "10.20.0.0/16"

  validation {
    condition     = can(cidrhost(var.vpc_cidr, 0)) && endswith(var.vpc_cidr, "/16")
    error_message = "vpc_cidr must be a valid /16 CIDR block."
  }
}

variable "az_count" {
  description = "Number of availability zones to use (the load balancer and Multi-AZ database need at least 2)."
  type        = number
  default     = 2

  validation {
    condition     = var.az_count >= 2 && var.az_count <= 3
    error_message = "az_count must be 2 or 3."
  }
}

variable "single_nat_gateway" {
  description = "true = one shared NAT gateway (cheaper, one AZ is a single point of failure for outbound traffic); false = one per AZ."
  type        = bool
  default     = true
}

variable "kms_key_arn" {
  description = "Key used to encrypt the flow log group."
  type        = string
}

variable "log_retention_days" {
  description = "Retention of flow logs."
  type        = number
  default     = 30
}

variable "permissions_boundary_arn" {
  description = "Permissions boundary attached to the roles this module creates (required by the pipeline's IAM rights)."
  type        = string
  default     = null
}
