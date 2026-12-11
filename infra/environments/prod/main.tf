# Production: HTTPS only, a NAT gateway per zone, Multi-AZ database, two or more API tasks,
# firewall, deletion protection and final snapshots.

provider "aws" {
  region = var.region
  default_tags {
    tags = {
      Project     = "incivra"
      Environment = "prod"
      ManagedBy   = "terraform"
    }
  }
}

module "platform" {
  source = "../../modules/platform"

  environment           = "prod"
  production_safeguards = true
  image_tag             = var.image_tag
  run_migrations        = var.run_migrations
  certificate_arn       = var.certificate_arn
  domain_name           = var.domain_name

  single_nat_gateway       = false
  db_instance_class        = "db.t4g.small"
  db_multi_az              = true
  db_backup_retention_days = 14
  api_min_count            = 2
  api_max_count            = 6
  worker_count             = 2
  worker_concurrency       = 20
  db_connections_alarm     = 140
  container_insights       = true
  enable_waf               = true
  alert_emails             = var.alert_emails
  log_retention_days       = 90
}
