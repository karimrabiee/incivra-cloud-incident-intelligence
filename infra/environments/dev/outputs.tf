output "application_url_host" {
  description = "Load balancer DNS name."
  value       = module.platform.application_url_host
}

output "ecr_repository_url" {
  description = "Image repository."
  value       = module.platform.ecr_repository_url
}

output "cluster_name" {
  description = "ECS cluster."
  value       = module.platform.cluster_name
}

output "api_service_name" {
  description = "ECS API service."
  value       = module.platform.api_service_name
}

output "worker_service_name" {
  description = "ECS worker service."
  value       = module.platform.worker_service_name
}

output "migrate_task_family" {
  description = "Migration task family."
  value       = module.platform.migrate_task_family
}

output "task_subnet_ids" {
  description = "Subnets for one-off tasks."
  value       = module.platform.task_subnet_ids
}

output "task_security_group_id" {
  description = "Security group for one-off tasks."
  value       = module.platform.task_security_group_id
}

output "alerts_topic_arn" {
  description = "Alarm topic."
  value       = module.platform.alerts_topic_arn
}
