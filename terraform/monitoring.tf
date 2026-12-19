resource "aws_cloudwatch_log_group" "container_insights_performance" {
  name              = "/aws/containerinsights/${var.local_kubernetes_cluster_name}/performance"
  retention_in_days = 7
}

resource "aws_cloudwatch_metric_alarm" "worker_cpu_spike" {
  alarm_name          = "${var.environment}-stream-consumer-cpu-spike"
  alarm_description   = "Peak stream-consumer pod CPU utilization is above 80 percent."
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 2
  datapoints_to_alarm = 2
  threshold           = 80
  treat_missing_data  = "notBreaching"

  metric_query {
    id          = "peak_cpu"
    expression  = "MAX(SEARCH('{ContainerInsights,ClusterName,Namespace,PodName} MetricName=\"pod_cpu_utilization\" ClusterName=\"${var.local_kubernetes_cluster_name}\" Namespace=\"${var.worker_namespace}\"', 'Average', 60))"
    return_data = true
  }
}

resource "aws_cloudwatch_metric_alarm" "worker_memory_pressure" {
  alarm_name          = "${var.environment}-stream-consumer-memory-pressure"
  alarm_description   = "Peak stream-consumer pod memory utilization is above 85 percent."
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 2
  datapoints_to_alarm = 2
  threshold           = 85
  treat_missing_data  = "notBreaching"

  metric_query {
    id          = "peak_memory"
    expression  = "MAX(SEARCH('{ContainerInsights,ClusterName,Namespace,PodName} MetricName=\"pod_memory_utilization\" ClusterName=\"${var.local_kubernetes_cluster_name}\" Namespace=\"${var.worker_namespace}\"', 'Average', 60))"
    return_data = true
  }
}

resource "aws_cloudwatch_event_rule" "container_insights_alarm" {
  name        = "${var.environment}-container-insights-alarm"
  description = "Forward stream-consumer CloudWatch alarm transitions to the incident adapter."

  event_pattern = jsonencode({
    source        = ["aws.cloudwatch"]
    "detail-type" = ["CloudWatch Alarm State Change"]
    detail = {
      state = {
        value = ["ALARM"]
      }
      alarmName = [
        aws_cloudwatch_metric_alarm.worker_cpu_spike.alarm_name,
        aws_cloudwatch_metric_alarm.worker_memory_pressure.alarm_name
      ]
    }
  })
}

resource "aws_cloudwatch_event_connection" "incident_webhook" {
  count              = var.incident_webhook_url == "" ? 0 : 1
  name               = "${var.environment}-incident-webhook"
  authorization_type = "API_KEY"

  auth_parameters {
    api_key {
      key   = "x-api-key"
      value = var.incident_webhook_api_key
    }
  }
}

resource "aws_cloudwatch_event_api_destination" "incident_webhook" {
  count                             = var.incident_webhook_url == "" ? 0 : 1
  name                              = "${var.environment}-incident-webhook"
  description                       = "MCP incident adapter for Container Insights alarms"
  invocation_endpoint               = var.incident_webhook_url
  http_method                       = "POST"
  invocation_rate_limit_per_second  = 5
  connection_arn                    = aws_cloudwatch_event_connection.incident_webhook[0].arn
}

resource "aws_cloudwatch_event_target" "incident_webhook" {
  count     = var.incident_webhook_url == "" ? 0 : 1
  rule      = aws_cloudwatch_event_rule.container_insights_alarm.name
  target_id = "incident-webhook"
  arn       = aws_cloudwatch_event_api_destination.incident_webhook[0].arn
}