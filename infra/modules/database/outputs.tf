output "security_group_id" {
  description = "Database security group; the application module adds its ingress rule here."
  value       = aws_security_group.database.id
}

output "instance_id" {
  description = "RDS instance identifier (for alarms)."
  value       = aws_db_instance.this.identifier
}

output "host" {
  description = "Database host name."
  value       = aws_db_instance.this.address
}

output "port" {
  description = "Database port."
  value       = aws_db_instance.this.port
}

output "name" {
  description = "Database name."
  value       = aws_db_instance.this.db_name
}

output "owner_secret_arn" {
  description = "RDS-managed secret (JSON with username and password) of the owner. Created and rotated by RDS."
  value       = aws_db_instance.this.master_user_secret[0].secret_arn
}

output "app_user" {
  description = "Unprivileged role the API and worker use."
  value       = local.app_user
}

output "app_password_secret_arn" {
  description = "Secret holding the password of the application role."
  value       = aws_secretsmanager_secret.app_password.arn

  # A task that starts before the first value exists would fail to read the secret.
  depends_on = [aws_secretsmanager_secret_version.app_password]
}
