output "application_url_host" {
  description = "Load balancer DNS name (point your domain's CNAME or alias record here)."
  value       = module.app.alb_dns_name
}

output "ecr_repository_url" {
  description = "Where the pipeline pushes images."
  value       = module.registry.repository_url
}

output "cluster_name" {
  description = "ECS cluster."
  value       = module.app.cluster_name
}

output "api_service_name" {
  description = "ECS API service."
  value       = module.app.api_service_name
}

output "worker_service_name" {
  description = "ECS worker service."
  value       = module.app.worker_service_name
}

output "migrate_task_family" {
  description = "One-off migration task family."
  value       = module.app.migrate_task_family
}

output "task_subnet_ids" {
  description = "Subnets for one-off tasks."
  value       = module.app.task_subnet_ids
}

output "task_security_group_id" {
  description = "Security group for one-off tasks."
  value       = module.app.task_security_group_id
}

output "alerts_topic_arn" {
  description = "SNS topic for alarms."
  value       = module.observability.alerts_topic_arn
}

output "metrics_token_secret_arn" {
  description = "Secret with the /metrics bearer token."
  value       = module.app.metrics_token_secret_arn
}
