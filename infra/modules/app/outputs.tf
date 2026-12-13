output "alb_dns_name" {
  description = "Public DNS name of the load balancer."
  value       = aws_lb.this.dns_name
}

output "alb_arn_suffix" {
  description = "Load balancer identifier used in CloudWatch dimensions."
  value       = aws_lb.this.arn_suffix
}

output "target_group_arn_suffix" {
  description = "Target group identifier used in CloudWatch dimensions."
  value       = aws_lb_target_group.api.arn_suffix
}

output "alb_arn" {
  description = "Load balancer ARN (for attaching a web ACL)."
  value       = aws_lb.this.arn
}

output "cluster_name" {
  description = "ECS cluster name."
  value       = aws_ecs_cluster.this.name
}

output "cluster_arn" {
  description = "ECS cluster ARN."
  value       = aws_ecs_cluster.this.arn
}

output "api_service_name" {
  description = "API service name."
  value       = aws_ecs_service.api.name
}

output "worker_service_name" {
  description = "Worker service name."
  value       = aws_ecs_service.worker.name
}

output "migrate_task_family" {
  description = "Family of the one-off migration task."
  value       = aws_ecs_task_definition.migrate.family
}

output "task_subnet_ids" {
  description = "Subnets to run one-off tasks in."
  value       = var.private_subnet_ids
}

output "task_security_group_id" {
  description = "Security group for one-off tasks."
  value       = aws_security_group.tasks.id
}

output "metrics_token_secret_arn" {
  description = "Secret holding the /metrics bearer token."
  value       = aws_secretsmanager_secret.metrics_token.arn
}
