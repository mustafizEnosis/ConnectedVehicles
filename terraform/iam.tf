# IAM Role for ECS task execution (for pulling images and CloudWatch logs)
resource "aws_iam_role" "ecs_task_execution" {
  name = "${var.environment}-ecs-task-execution-role"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Action = "sts:AssumeRole"
        Effect = "Allow"
        Principal = {
          Service = "ecs-tasks.amazonaws.com"
        }
      }
    ]
  })
}

# Managed policy for ECS task execution
resource "aws_iam_role_policy_attachment" "ecs_execution_AmazonEC2ContainerServiceforEC2Role" {
  role       = aws_iam_role.ecs_task_execution.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AmazonEC2ContainerServiceforEC2Role"
}

# IAM Role for ECS task (for the container to access S3 and IoT Core)
resource "aws_iam_role" "ecs_task" {
  name = "${var.environment}-ecs-task-role"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Action = "sts:AssumeRole"
        Effect = "Allow"
        Principal = {
          Service = "ecs-tasks.amazonaws.com"
        }
      }
    ]
  })
}

# Policy for ECS task to read from S3 bucket
resource "aws_iam_policy" "ecs_task_s3_read" {
  name        = "${var.environment}-ecs-task-s3-read"
  description = "Allow reading from the OBD-II logs S3 bucket"

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = [
          "s3:GetObject",
          "s3:ListBucket"
        ]
        Resource = [
          aws_s3_bucket.logs.arn,
          "${aws_s3_bucket.logs.arn}/*"
        ]
      }
    ]
  })
}

# Policy for ECS task to publish to AWS IoT Core
resource "aws_iam_policy" "ecs_task_iot_publish" {
  name        = "${var.environment}-ecs-task-iot-publish"
  description = "Allow publishing to AWS IoT Core MQTT topics"

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = [
          "iot:Publish",
          "iot:Connect"
        ]
        Resource = [
          # Allow connecting to IoT Core
          "arn:aws:iot:${data.aws_region.current.name}:${data.aws_caller_identity.current.account_id}:client/*",
          # Allow publishing to our specific topic (we can use a wildcard for the topic if needed)
          "arn:aws:iot:${data.aws_region.current.name}:${data.aws_caller_identity.current.account_id}:topic/${var.mqtt_topic}"
        ]
      }
    ]
  })
}

# Attach policies to the ECS task role
resource "aws_iam_role_policy_attachment" "ecs_task_s3_read" {
  role       = aws_iam_role.ecs_task.name
  policy_arn = aws_iam_policy.ecs_task_s3_read.arn
}

resource "aws_iam_role_policy_attachment" "ecs_task_iot_publish" {
  role       = aws_iam_role.ecs_task.name
  policy_arn = aws_iam_policy.ecs_task_iot_publish.arn
}

# IAM Role for IoT Core topic rule to write to Kinesis
resource "aws_iam_role" "iot_topic_rule_kinesis" {
  name = "${var.environment}-iot-topic-rule-kinesis-role"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Action = "sts:AssumeRole"
        Effect = "Allow"
        Principal = {
          Service = "iot.amazonaws.com"
        }
      }
    ]
  })
}

# Policy for IoT Core to put records on the telemetry Kinesis stream
resource "aws_iam_policy" "iot_topic_rule_kinesis" {
  name        = "${var.environment}-iot-topic-rule-kinesis-policy"
  description = "Allow IoT Core to write telemetry records to the Kinesis stream"

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = [
          "kinesis:PutRecord",
          "kinesis:PutRecords"
        ]
        Resource = aws_kinesis_stream.telemetry.arn
      }
    ]
  })
}

# Attach the policy to the IoT Core role
resource "aws_iam_role_policy_attachment" "iot_topic_rule_kinesis" {
  role       = aws_iam_role.iot_topic_rule_kinesis.name
  policy_arn = aws_iam_policy.iot_topic_rule_kinesis.arn
}

resource "aws_iam_role" "eks_cluster" {
  name = "${var.environment}-eks-cluster-role"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Action = "sts:AssumeRole"
      Effect = "Allow"
      Principal = {
        Service = "eks.amazonaws.com"
      }
    }]
  })
}

resource "aws_iam_role_policy_attachment" "eks_cluster" {
  role       = aws_iam_role.eks_cluster.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonEKSClusterPolicy"
}

resource "aws_iam_role" "eks_node" {
  name = "${var.environment}-eks-node-role"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Action = "sts:AssumeRole"
      Effect = "Allow"
      Principal = {
        Service = "ec2.amazonaws.com"
      }
    }]
  })
}

resource "aws_iam_role_policy_attachment" "eks_node_worker" {
  role       = aws_iam_role.eks_node.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonEKSWorkerNodePolicy"
}

resource "aws_iam_role_policy_attachment" "eks_node_cni" {
  role       = aws_iam_role.eks_node.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonEKS_CNI_Policy"
}

resource "aws_iam_role_policy_attachment" "eks_node_ecr" {
  role       = aws_iam_role.eks_node.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonEC2ContainerRegistryReadOnly"
}

resource "aws_iam_policy" "eks_node_vehicle_telemetry_write" {
  name        = "${var.environment}-eks-node-vehicle-telemetry-write"
  description = "Allow EKS workloads to update current vehicle telemetry"

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["dynamodb:PutItem"]
      Resource = aws_dynamodb_table.vehicle_telemetry.arn
    }]
  })
}

resource "aws_iam_role_policy_attachment" "eks_node_vehicle_telemetry_write" {
  role       = aws_iam_role.eks_node.name
  policy_arn = aws_iam_policy.eks_node_vehicle_telemetry_write.arn
}

# Data sources for current region and account ID
data "aws_region" "current" {}
data "aws_caller_identity" "current" {}

locals {
  kinesis_consumer_application_name = "${var.environment}-obd-ii-stream-consumer"
}

resource "aws_iam_policy" "eks_node_kinesis_consumer" {
  name        = "${var.environment}-eks-node-kinesis-consumer"
  description = "Allow KCL workers and KEDA to consume and scale the Kinesis telemetry stream"

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Action = [
          "kinesis:DescribeStream",
          "kinesis:DescribeStreamSummary",
          "kinesis:GetRecords",
          "kinesis:GetShardIterator",
          "kinesis:ListShards"
        ]
        Resource = aws_kinesis_stream.telemetry.arn
      },
      {
        Effect = "Allow"
        Action = [
          "dynamodb:CreateTable"
        ]
        Resource = "arn:aws:dynamodb:${var.aws_region}:${data.aws_caller_identity.current.account_id}:table/${local.kinesis_consumer_application_name}*"
      },
      {
        Effect = "Allow"
        Action = [
          "dynamodb:BatchWriteItem",
          "dynamodb:DeleteItem",
          "dynamodb:DescribeTable",
          "dynamodb:GetItem",
          "dynamodb:PutItem",
          "dynamodb:Query",
          "dynamodb:Scan",
          "dynamodb:UpdateItem",
          "dynamodb:UpdateTable"
        ]
        Resource = [
          "arn:aws:dynamodb:${var.aws_region}:${data.aws_caller_identity.current.account_id}:table/${local.kinesis_consumer_application_name}*",
          "arn:aws:dynamodb:${var.aws_region}:${data.aws_caller_identity.current.account_id}:table/${local.kinesis_consumer_application_name}*/index/*"
        ]
      },
      {
        Effect = "Allow"
        Action = [
          "cloudwatch:GetMetricData",
          "cloudwatch:PutMetricData"
        ]
        Resource = "*"
      }
    ]
  })
}

resource "aws_iam_role_policy_attachment" "eks_node_kinesis_consumer" {
  role       = aws_iam_role.eks_node.name
  policy_arn = aws_iam_policy.eks_node_kinesis_consumer.arn
}