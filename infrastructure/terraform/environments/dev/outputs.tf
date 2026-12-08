
output "deployment_context" {
  description = "Non-sensitive deployment configuration."

  value = {
    project     = var.project_name
    environment = var.environment
    aws_region  = var.aws_region
  }
}

output "vpc_id" {
  description = "PulseWatch VPC ID."
  value       = module.networking.vpc_id
}

output "public_subnet_ids" {
  description = "Public subnet IDs."
  value       = module.networking.public_subnet_ids
}

output "app_subnet_ids" {
  description = "Private application subnet IDs."
  value       = module.networking.app_subnet_ids
}

output "database_subnet_ids" {
  description = "Isolated database subnet IDs."
  value       = module.networking.database_subnet_ids
}
