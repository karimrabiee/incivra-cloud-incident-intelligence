# Development: cheap and disposable. HTTP only, one NAT gateway, one small single-zone database.
# Destroy it when you are not using it (see docs/infrastructure/COST_AND_CLEANUP.md).

provider "aws" {
  region = var.region
  default_tags {
    tags = {
      Project     = "incivra"
      Environment = "dev"
      ManagedBy   = "terraform"
    }
  }
}

module "platform" {
  source = "../../modules/platform"

  environment           = "dev"
  production_safeguards = false
  image_tag             = var.image_tag
  run_migrations        = var.run_migrations

  single_nat_gateway       = true
  db_instance_class        = "db.t4g.micro"
  db_multi_az              = false
  db_backup_retention_days = 1
  api_min_count            = 1
  api_max_count            = 2
  worker_concurrency       = 8
  db_connections_alarm     = 60
  container_insights       = false
  enable_waf               = false
  alert_emails             = var.alert_emails
  log_retention_days       = 14
}
