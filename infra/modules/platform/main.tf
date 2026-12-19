# The whole INCIVRA platform for one environment. The environment folders (dev, prod) call this
# module with different values; nothing else differs between them.

data "aws_caller_identity" "current" {}

locals {
  name = "${var.project}-${var.environment}"

  # Created by the bootstrap stack; the pipeline may only create roles that carry it.
  boundary_arn = "arn:aws:iam::${data.aws_caller_identity.current.account_id}:policy/${local.name}-workload-boundary"

  # One switch decides every "protect the data" setting, so dev stays cheap to throw away and
  # prod stays hard to destroy by accident.
  safe = var.production_safeguards
}

# Fail early, with a clear message, instead of deploying an unsafe production.
resource "terraform_data" "guard" {
  lifecycle {
    precondition {
      condition     = !local.safe || var.certificate_arn != null
      error_message = "production_safeguards = true requires certificate_arn (HTTPS)."
    }
    precondition {
      condition     = !local.safe || var.api_min_count >= 2
      error_message = "production_safeguards = true requires api_min_count >= 2 (one task per zone)."
    }
  }
}

module "kms" {
  source                  = "../kms"
  name                    = local.name
  deletion_window_in_days = local.safe ? 30 : 7
}

module "network" {
  source             = "../network"
  name               = local.name
  vpc_cidr           = var.vpc_cidr
  az_count           = 2
  single_nat_gateway = var.single_nat_gateway
  kms_key_arn        = module.kms.key_arn
  log_retention_days = var.log_retention_days

  permissions_boundary_arn = local.boundary_arn
}

module "registry" {
  source       = "../registry"
  name         = local.name
  kms_key_arn  = module.kms.key_arn
  force_delete = !local.safe
}

module "database" {
  source                      = "../database"
  name                        = local.name
  vpc_id                      = module.network.vpc_id
  subnet_ids                  = module.network.database_subnet_ids
  kms_key_arn                 = module.kms.key_arn
  instance_class              = var.db_instance_class
  multi_az                    = var.db_multi_az
  backup_retention_days       = var.db_backup_retention_days
  log_retention_days          = var.log_retention_days
  deletion_protection         = local.safe
  skip_final_snapshot         = !local.safe
  apply_immediately           = !local.safe
  secret_recovery_window_days = local.safe ? 7 : 0
}

module "app" {
  source                           = "../app"
  name                             = local.name
  vpc_id                           = module.network.vpc_id
  vpc_cidr                         = module.network.vpc_cidr
  public_subnet_ids                = module.network.public_subnet_ids
  private_subnet_ids               = module.network.private_subnet_ids
  image                            = "${module.registry.repository_url}:${var.image_tag}"
  kms_key_arn                      = module.kms.key_arn
  database_security_group_id       = module.database.security_group_id
  database_host                    = module.database.host
  database_port                    = module.database.port
  database_name                    = module.database.name
  database_owner_secret_arn        = module.database.owner_secret_arn
  database_app_user                = module.database.app_user
  database_app_password_secret_arn = module.database.app_password_secret_arn
  run_migrations                   = var.run_migrations
  certificate_arn                  = var.certificate_arn
  domain_name                      = var.domain_name
  allowed_ports                    = var.allowed_ports
  log_retention_days               = var.log_retention_days
  api_min_count                    = var.api_min_count
  api_max_count                    = var.api_max_count
  worker_count                     = var.worker_count
  worker_concurrency               = var.worker_concurrency
  container_insights               = var.container_insights
  alb_deletion_protection          = local.safe
  force_destroy_logs               = !local.safe
  secret_recovery_window_days      = local.safe ? 7 : 0
  permissions_boundary_arn         = local.boundary_arn
  trusted_proxy_cidrs              = module.network.public_subnet_cidrs
}

module "observability" {
  source                  = "../observability"
  name                    = local.name
  kms_key_arn             = module.kms.key_arn
  alert_emails            = var.alert_emails
  alb_arn_suffix          = module.app.alb_arn_suffix
  target_group_arn_suffix = module.app.target_group_arn_suffix
  ecs_cluster_name        = module.app.cluster_name
  ecs_cluster_arn         = module.app.cluster_arn
  ecs_service_names       = [module.app.api_service_name, module.app.worker_service_name]
  db_instance_id          = module.database.instance_id
  container_insights      = var.container_insights
  min_healthy_targets     = var.api_min_count
  nat_gateway_ids         = module.network.nat_gateway_ids
  db_connections_alarm    = var.db_connections_alarm
}

module "waf" {
  count   = var.enable_waf ? 1 : 0
  source  = "../waf"
  name    = local.name
  alb_arn = module.app.alb_arn

  kms_key_arn        = module.kms.key_arn
  log_retention_days = var.log_retention_days
}
