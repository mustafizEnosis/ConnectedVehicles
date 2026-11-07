terraform {
  required_version = ">= 1.0.0"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "6.53.0"
    }
  }
  backend "s3" {
    bucket                      = "terraform-state-bucket"
    key                         = "dev/terraform.tfstate"
    region                      = "us-east-1"
    endpoint                    = "http://host.docker.internal:4566"
    force_path_style            = true
    skip_credentials_validation = true
    skip_metadata_api_check     = true
  }
}

provider "aws" {
  region                      = var.aws_region
  s3_use_path_style           = true
  skip_credentials_validation = true
  skip_requesting_account_id  = true
  skip_region_validation      = true
  skip_metadata_api_check     = true
  endpoints {
    cloudwatch = var.aws_endpoint_url
    dynamodb   = var.aws_endpoint_url
    ec2        = var.aws_endpoint_url
    ecr        = var.aws_endpoint_url
    ecs        = var.aws_endpoint_url
    eks        = var.aws_endpoint_url
    events     = var.aws_endpoint_url
    iam        = var.aws_endpoint_url
    iot        = var.aws_endpoint_url
    kinesis    = var.aws_endpoint_url
    logs       = var.aws_endpoint_url
    mq         = var.aws_endpoint_url
    s3         = var.aws_endpoint_url
    s3control  = var.aws_endpoint_url
    sqs        = var.aws_endpoint_url
    sts        = var.aws_endpoint_url
  }
}