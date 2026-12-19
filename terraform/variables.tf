variable "aws_region" {
  description = "AWS region to deploy resources"
  type        = string
  default     = "us-east-1"
}

variable "aws_endpoint_url" {
  description = "Local AWS-compatible endpoint used for all provider services"
  type        = string
  default     = "http://host.docker.internal:4566"
}

variable "local_kubernetes_cluster_name" {
  description = "EKS cluster name reported by the local Container Insights metrics agent"
  type        = string
  default     = "dev-obd-ii-eks"
}

variable "worker_namespace" {
  description = "Kubernetes namespace used for the Kinesis stream consumer"
  type        = string
  default     = "telemetry"
}

variable "eks_node_instance_type" {
  description = "Instance type for EKS managed worker nodes"
  type        = string
  default     = "t3.small"
}

variable "eks_kubernetes_version" {
  description = "Kubernetes version for the EKS cluster"
  type        = string
  default     = "1.29"
}

variable "eks_node_min_size" {
  description = "Minimum number of EKS worker nodes"
  type        = number
  default     = 1
}

variable "eks_node_desired_size" {
  description = "Desired number of EKS worker nodes"
  type        = number
  default     = 2
}

variable "eks_node_max_size" {
  description = "Maximum number of EKS worker nodes"
  type        = number
  default     = 4

  validation {
    condition     = var.eks_node_min_size <= var.eks_node_desired_size && var.eks_node_desired_size <= var.eks_node_max_size
    error_message = "EKS node sizes must satisfy min_size <= desired_size <= max_size."
  }
}

variable "incident_webhook_url" {
  description = "HTTP webhook adapter that accepts EventBridge alarm events"
  type        = string
  default     = ""
}

variable "incident_webhook_api_key" {
  description = "API key for the incident webhook adapter"
  type        = string
  sensitive   = true
  default     = ""

  validation {
    condition     = (var.incident_webhook_url == "") == (var.incident_webhook_api_key == "")
    error_message = "Set both incident_webhook_url and incident_webhook_api_key, or leave both empty."
  }
}

variable "vpc_cidr" {
  description = "CIDR block for the VPC"
  type        = string
  default     = "10.0.0.0/16"
}

variable "public_subnet_cidrs" {
  description = "List of public subnet CIDR blocks"
  type        = list(string)
  default     = ["10.0.1.0/24", "10.0.2.0/24"]
}

variable "private_subnet_cidrs" {
  description = "List of private subnet CIDR blocks"
  type        = list(string)
  default     = ["10.0.101.0/24", "10.0.102.0/24"]
}

variable "environment" {
  description = "Environment name (e.g., dev, prod)"
  type        = string
  default     = "dev"
}

variable "cluster_name" {
  description = "Name of the ECS cluster"
  type        = string
  default     = "obd-ii-replay-cluster"
}

variable "desired_count" {
  description = "Desired count of tasks in the ECS service (for the replay engine)"
  type        = number
  default     = 1
}

variable "mqtt_topic" {
  description = "MQTT topic for OBD-II telemetry"
  type        = string
  default     = "obdii-telemetry"
}

variable "kinesis_shard_count" {
  description = "Kinesis shard count and KEDA consumer max replica count"
  type        = number
  default     = 4

  validation {
    condition     = var.kinesis_shard_count >= 1 && floor(var.kinesis_shard_count) == var.kinesis_shard_count
    error_message = "kinesis_shard_count must be a positive whole number."
  }
}

variable "kinesis_retention_hours" {
  description = "Kinesis stream data retention period in hours (24-168)"
  type        = number
  default     = 24
}

variable "mq_broker_instance_type" {
  description = "Amazon MQ broker instance type"
  type        = string
  default     = "mq.t3.micro"
}

variable "mq_broker_engine_type" {
  description = "Amazon MQ broker engine type"
  type        = string
  default     = "RABBITMQ"
}

variable "mq_broker_engine_version" {
  description = "Amazon MQ broker engine version"
  type        = string
  default     = "5.15.0"
}

variable "mq_broker_username" {
  description = "Amazon MQ broker username"
  type        = string
  default     = "admin"
}

variable "mq_broker_password" {
  description = "Amazon MQ broker password (sensitive)"
  type        = string
  sensitive   = true
}

variable "logs_bucket_name" {
  description = "Name of the S3 bucket for storing driving logs. If empty, a unique name will be generated."
  type        = string
  default     = ""
}