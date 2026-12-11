output "plan_role_arn" {
  description = "Role for pull-request plans."
  value       = aws_iam_role.plan.arn
}

output "deploy_role_arn" {
  description = "Role for deployments."
  value       = aws_iam_role.deploy.arn
}

output "workload_boundary_arn" {
  description = "Permissions boundary every pipeline-created role must carry."
  value       = aws_iam_policy.workload_boundary.arn
}
