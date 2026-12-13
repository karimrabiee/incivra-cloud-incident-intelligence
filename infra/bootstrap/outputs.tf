output "state_bucket" {
  description = "Bucket for backend.hcl."
  value       = aws_s3_bucket.state.id
}

output "state_kms_key_arn" {
  description = "Key for backend.hcl."
  value       = module.state_key.key_arn
}

output "region" {
  description = "Region for backend.hcl."
  value       = var.region
}

output "dev_plan_role_arn" {
  description = "Repository variable AWS_PLAN_ROLE_ARN_DEV."
  value       = module.ci_dev.plan_role_arn
}

output "dev_deploy_role_arn" {
  description = "Variable AWS_DEPLOY_ROLE_ARN in the GitHub Environment named dev."
  value       = module.ci_dev.deploy_role_arn
}

output "prod_plan_role_arn" {
  description = "Repository variable AWS_PLAN_ROLE_ARN_PROD."
  value       = module.ci_prod.plan_role_arn
}

output "prod_deploy_role_arn" {
  description = "Variable AWS_DEPLOY_ROLE_ARN in the GitHub Environment named production."
  value       = module.ci_prod.deploy_role_arn
}
