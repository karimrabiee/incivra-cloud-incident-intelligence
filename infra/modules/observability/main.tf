# Alarms notify one SNS topic. Every alarm treats missing data as "not breaching" except the
# ones where silence itself means trouble.

resource "aws_sns_topic" "alerts" {
  name              = "${var.name}-alerts"
  kms_master_key_id = var.kms_key_arn
}

resource "aws_sns_topic_subscription" "email" {
  for_each  = toset(var.alert_emails)
  topic_arn = aws_sns_topic.alerts.arn
  protocol  = "email"
  endpoint  = each.value
}

data "aws_caller_identity" "current" {}

locals {
  alarm_actions = [aws_sns_topic.alerts.arn]
}

resource "aws_cloudwatch_metric_alarm" "alb_5xx" {
  alarm_name          = "${var.name}-alb-5xx"
  alarm_description   = "The API returned server errors (5xx) for 3 of the last 5 minutes."
  namespace           = "AWS/ApplicationELB"
  metric_name         = "HTTPCode_Target_5XX_Count"
  statistic           = "Sum"
  period              = 60
  evaluation_periods  = 5
  datapoints_to_alarm = 3
  threshold           = 5
  comparison_operator = "GreaterThanOrEqualToThreshold"
  treat_missing_data  = "notBreaching"
  dimensions          = { LoadBalancer = var.alb_arn_suffix, TargetGroup = var.target_group_arn_suffix }
  alarm_actions       = local.alarm_actions
  ok_actions          = local.alarm_actions
}

resource "aws_cloudwatch_metric_alarm" "unhealthy_targets" {
  alarm_name          = "${var.name}-unhealthy-targets"
  alarm_description   = "At least one API task fails the load balancer health check."
  namespace           = "AWS/ApplicationELB"
  metric_name         = "UnHealthyHostCount"
  statistic           = "Maximum"
  period              = 60
  evaluation_periods  = 3
  threshold           = 1
  comparison_operator = "GreaterThanOrEqualToThreshold"
  treat_missing_data  = "notBreaching"
  dimensions          = { LoadBalancer = var.alb_arn_suffix, TargetGroup = var.target_group_arn_suffix }
  alarm_actions       = local.alarm_actions
  ok_actions          = local.alarm_actions
}

resource "aws_cloudwatch_metric_alarm" "alb_latency" {
  alarm_name          = "${var.name}-alb-latency-p95"
  alarm_description   = "95th percentile response time above 2 seconds for 10 minutes."
  namespace           = "AWS/ApplicationELB"
  metric_name         = "TargetResponseTime"
  extended_statistic  = "p95"
  period              = 60
  evaluation_periods  = 10
  threshold           = 2
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  dimensions          = { LoadBalancer = var.alb_arn_suffix, TargetGroup = var.target_group_arn_suffix }
  alarm_actions       = local.alarm_actions
  ok_actions          = local.alarm_actions
}

resource "aws_cloudwatch_metric_alarm" "service_cpu" {
  for_each            = toset(var.ecs_service_names)
  alarm_name          = "${var.name}-${each.key}-cpu"
  alarm_description   = "${each.key} service CPU above 85% for 10 minutes."
  namespace           = "AWS/ECS"
  metric_name         = "CPUUtilization"
  statistic           = "Average"
  period              = 60
  evaluation_periods  = 10
  threshold           = 85
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  dimensions          = { ClusterName = var.ecs_cluster_name, ServiceName = each.key }
  alarm_actions       = local.alarm_actions
  ok_actions          = local.alarm_actions
}

resource "aws_cloudwatch_metric_alarm" "service_memory" {
  for_each            = toset(var.ecs_service_names)
  alarm_name          = "${var.name}-${each.key}-memory"
  alarm_description   = "${each.key} service memory above 85% for 10 minutes."
  namespace           = "AWS/ECS"
  metric_name         = "MemoryUtilization"
  statistic           = "Average"
  period              = 60
  evaluation_periods  = 10
  threshold           = 85
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  dimensions          = { ClusterName = var.ecs_cluster_name, ServiceName = each.key }
  alarm_actions       = local.alarm_actions
  ok_actions          = local.alarm_actions
}

resource "aws_cloudwatch_metric_alarm" "db_cpu" {
  alarm_name          = "${var.name}-db-cpu"
  alarm_description   = "Database CPU above 80% for 15 minutes."
  namespace           = "AWS/RDS"
  metric_name         = "CPUUtilization"
  statistic           = "Average"
  period              = 60
  evaluation_periods  = 15
  threshold           = 80
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  dimensions          = { DBInstanceIdentifier = var.db_instance_id }
  alarm_actions       = local.alarm_actions
  ok_actions          = local.alarm_actions
}

resource "aws_cloudwatch_metric_alarm" "db_storage" {
  alarm_name          = "${var.name}-db-free-storage"
  alarm_description   = "Database free storage below ${var.db_free_storage_alarm_gb} GB."
  namespace           = "AWS/RDS"
  metric_name         = "FreeStorageSpace"
  statistic           = "Minimum"
  period              = 300
  evaluation_periods  = 1
  threshold           = var.db_free_storage_alarm_gb * 1024 * 1024 * 1024
  comparison_operator = "LessThanThreshold"
  treat_missing_data  = "breaching" # no data from the database is itself a problem
  dimensions          = { DBInstanceIdentifier = var.db_instance_id }
  alarm_actions       = local.alarm_actions
  ok_actions          = local.alarm_actions
}

resource "aws_cloudwatch_metric_alarm" "db_connections" {
  alarm_name          = "${var.name}-db-connections"
  alarm_description   = "Database connections above ${var.db_connections_alarm}."
  namespace           = "AWS/RDS"
  metric_name         = "DatabaseConnections"
  statistic           = "Maximum"
  period              = 60
  evaluation_periods  = 5
  threshold           = var.db_connections_alarm
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  dimensions          = { DBInstanceIdentifier = var.db_instance_id }
  alarm_actions       = local.alarm_actions
  ok_actions          = local.alarm_actions
}

# --- Worker -------------------------------------------------------------------------------
# A worker task in state RUNNING proves nothing: it can be stuck, cut off from the database, or
# alive but not producing results. So the alarms below watch what the worker itself reports
# (the metric lines it prints once a minute, see worker/telemetry.py) and what it achieves
# (how late checks are, how long since a check last ran). Together with the ECS container
# health check, which replaces a stuck task, they cover the four failure modes:
#   stuck process        -> worker_silent       (and ECS replaces the task)
#   no database          -> worker_database_down
#   falling behind       -> scheduler_lag
#   running, no results  -> no_recent_checks

locals {
  worker_dimensions = { Deployment = var.name }
}

resource "aws_cloudwatch_metric_alarm" "worker_silent" {
  alarm_name          = "${var.name}-worker-silent"
  alarm_description   = "No worker has reported for 3 of the last 5 minutes: stopped, stuck or crashing."
  namespace           = "Incivra/Worker"
  metric_name         = "LoopAlive"
  statistic           = "Sum"
  period              = 60
  evaluation_periods  = 5
  datapoints_to_alarm = 3
  threshold           = 1
  comparison_operator = "LessThanThreshold"
  treat_missing_data  = "breaching" # silence is the symptom
  dimensions          = local.worker_dimensions
  alarm_actions       = local.alarm_actions
  ok_actions          = local.alarm_actions
}

resource "aws_cloudwatch_metric_alarm" "worker_database_down" {
  alarm_name          = "${var.name}-worker-database-down"
  alarm_description   = "The worker cannot reach the database (3 minutes in a row)."
  namespace           = "Incivra/Worker"
  metric_name         = "DatabaseUp"
  statistic           = "Minimum"
  period              = 60
  evaluation_periods  = 3
  threshold           = 1
  comparison_operator = "LessThanThreshold"
  treat_missing_data  = "notBreaching" # worker_silent covers a missing worker
  dimensions          = local.worker_dimensions
  alarm_actions       = local.alarm_actions
  ok_actions          = local.alarm_actions
}

resource "aws_cloudwatch_metric_alarm" "scheduler_lag" {
  alarm_name          = "${var.name}-scheduler-lag"
  alarm_description   = "Checks are overdue by more than ${var.scheduler_lag_alarm_seconds} s for 5 minutes: the workers cannot keep up."
  namespace           = "Incivra/Worker"
  metric_name         = "SchedulerLagSeconds"
  statistic           = "Maximum"
  period              = 60
  evaluation_periods  = 5
  threshold           = var.scheduler_lag_alarm_seconds
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  dimensions          = local.worker_dimensions
  alarm_actions       = local.alarm_actions
  ok_actions          = local.alarm_actions
}

resource "aws_cloudwatch_metric_alarm" "no_recent_checks" {
  alarm_name          = "${var.name}-no-recent-checks"
  alarm_description   = "No monitor that runs every 5 minutes or faster has been checked for ${var.no_checks_alarm_seconds} s although the worker reports in."
  namespace           = "Incivra/Worker"
  metric_name         = "SecondsSinceLastCheck"
  statistic           = "Maximum"
  period              = 60
  evaluation_periods  = 5
  threshold           = var.no_checks_alarm_seconds
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  dimensions          = local.worker_dimensions
  alarm_actions       = local.alarm_actions
  ok_actions          = local.alarm_actions
}

resource "aws_cloudwatch_metric_alarm" "check_crashes" {
  alarm_name          = "${var.name}-check-crashes"
  alarm_description   = "Checks crashed with an unexpected error 5 or more times in 5 minutes (a bug, not a down site)."
  namespace           = "Incivra/Worker"
  metric_name         = "CheckCrashes"
  statistic           = "Sum"
  period              = 300
  evaluation_periods  = 1
  threshold           = 5
  comparison_operator = "GreaterThanOrEqualToThreshold"
  treat_missing_data  = "notBreaching"
  dimensions          = local.worker_dimensions
  alarm_actions       = local.alarm_actions
  ok_actions          = local.alarm_actions
}

# Task count from Container Insights (extra cost, so optional). It is the coarsest signal: it
# only says that no worker task exists at all.
resource "aws_cloudwatch_metric_alarm" "worker_running" {
  count               = var.container_insights ? 1 : 0
  alarm_name          = "${var.name}-worker-not-running"
  alarm_description   = "No worker task is running."
  namespace           = "ECS/ContainerInsights"
  metric_name         = "RunningTaskCount"
  statistic           = "Minimum"
  period              = 60
  evaluation_periods  = 3
  threshold           = 1
  comparison_operator = "LessThanThreshold"
  treat_missing_data  = "breaching"
  dimensions          = { ClusterName = var.ecs_cluster_name, ServiceName = "worker" }
  alarm_actions       = local.alarm_actions
  ok_actions          = local.alarm_actions
}

# A task that fails to start or whose main process exits is reported immediately by ECS.
# Normal replacements during a deployment have a different stop code and do not match.
resource "aws_cloudwatch_event_rule" "task_failed" {
  name        = "${var.name}-ecs-task-failed"
  description = "An API or worker task failed to start or its main process exited."
  event_pattern = jsonencode({
    source        = ["aws.ecs"]
    "detail-type" = ["ECS Task State Change"]
    detail = {
      clusterArn = [var.ecs_cluster_arn]
      lastStatus = ["STOPPED"]
      stopCode   = ["TaskFailedToStart", "EssentialContainerExited"]
    }
  })
}

resource "aws_cloudwatch_event_target" "task_failed" {
  rule      = aws_cloudwatch_event_rule.task_failed.name
  target_id = "alerts"
  arn       = aws_sns_topic.alerts.arn

  input_transformer {
    input_paths = {
      group  = "$.detail.group"
      code   = "$.detail.stopCode"
      reason = "$.detail.stoppedReason"
      task   = "$.detail.taskArn"
    }
    input_template = "\"ECS task stopped: <group> (<code>). Reason: <reason>. Task: <task>\""
  }
}

data "aws_iam_policy_document" "alerts_topic" {
  statement {
    sid       = "CloudWatchAlarms"
    actions   = ["sns:Publish"]
    resources = [aws_sns_topic.alerts.arn]
    principals {
      type        = "Service"
      identifiers = ["cloudwatch.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [data.aws_caller_identity.current.account_id]
    }
  }
  statement {
    sid       = "EventBridgeTaskFailures"
    actions   = ["sns:Publish"]
    resources = [aws_sns_topic.alerts.arn]
    principals {
      type        = "Service"
      identifiers = ["events.amazonaws.com"]
    }
    condition {
      test     = "ArnEquals"
      variable = "aws:SourceArn"
      values   = [aws_cloudwatch_event_rule.task_failed.arn]
    }
  }
}

resource "aws_sns_topic_policy" "alerts" {
  arn    = aws_sns_topic.alerts.arn
  policy = data.aws_iam_policy_document.alerts_topic.json
}

# Zero healthy targets raises no "unhealthy" alarm, so alarm on the healthy count itself.
resource "aws_cloudwatch_metric_alarm" "healthy_targets_low" {
  alarm_name          = "${var.name}-healthy-targets-low"
  alarm_description   = "Fewer healthy API tasks than the configured minimum (an outage when it is zero)."
  namespace           = "AWS/ApplicationELB"
  metric_name         = "HealthyHostCount"
  statistic           = "Minimum"
  period              = 60
  evaluation_periods  = 3
  threshold           = var.min_healthy_targets
  comparison_operator = "LessThanThreshold"
  treat_missing_data  = "breaching"
  dimensions          = { LoadBalancer = var.alb_arn_suffix, TargetGroup = var.target_group_arn_suffix }
  alarm_actions       = local.alarm_actions
  ok_actions          = local.alarm_actions
}

# Errors generated by the load balancer itself (no healthy target, timeouts, resets).
resource "aws_cloudwatch_metric_alarm" "alb_own_5xx" {
  alarm_name          = "${var.name}-alb-own-5xx"
  alarm_description   = "The load balancer itself returned 5xx responses (no healthy target or a broken backend)."
  namespace           = "AWS/ApplicationELB"
  metric_name         = "HTTPCode_ELB_5XX_Count"
  statistic           = "Sum"
  period              = 60
  evaluation_periods  = 3
  threshold           = 5
  comparison_operator = "GreaterThanOrEqualToThreshold"
  treat_missing_data  = "notBreaching"
  dimensions          = { LoadBalancer = var.alb_arn_suffix }
  alarm_actions       = local.alarm_actions
  ok_actions          = local.alarm_actions
}

# Port exhaustion on the NAT gateway makes checks fail although the targets are fine.
resource "aws_cloudwatch_metric_alarm" "nat_port_errors" {
  # Keyed by zone: a NAT gateway id does not exist until apply, so it cannot be a for_each key.
  for_each            = var.nat_gateway_ids
  alarm_name          = "${var.name}-nat-port-errors-${each.key}"
  alarm_description   = "NAT gateway ${each.value} (${each.key}) cannot allocate ports; outbound checks fail."
  namespace           = "AWS/NATGateway"
  metric_name         = "ErrorPortAllocation"
  statistic           = "Sum"
  period              = 300
  evaluation_periods  = 1
  threshold           = 0
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  dimensions          = { NatGatewayId = each.value }
  alarm_actions       = local.alarm_actions
  ok_actions          = local.alarm_actions
}
