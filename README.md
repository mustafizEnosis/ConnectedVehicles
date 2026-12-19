act -j plan -W .github/workflows/deploy-aws-terraform.yml     -s AWS_ACCESS_KEY_ID=test     -s AWS_SECRET_ACCESS_KEY=test     -s AWS_DEFAULT_REGION=us-east-1     -s AWS_ENDPOINT_URL=http://host.docker.internal:4566     -P ubuntu-latest=ghcr.io/catthehacker/ubuntu:act-latest    --input environment=dev     --input action=plan --container-options "-v $(pwd)/terraform/terraform.tfvars:/tmp/terraform.tfvars" --reuse

act -j apply -W .github/workflows/deploy-aws-terraform.yml     -s AWS_ACCESS_KEY_ID=test     -s AWS_SECRET_ACCESS_KEY=test     -s AWS_DEFAULT_REGION=us-east-1     -s AWS_ENDPOINT_URL=http://host.docker.internal:4566     -P ubuntu-latest=ghcr.io/catthehacker/ubuntu:act-latest    --input environment=dev     --input action=apply --container-options "-v $(pwd)/terraform/terraform.tfvars:/tmp/terraform.tfvars" --env TF_LOG=ERROR --reuse

act -j build_and_push -W .github/workflows/deploy-to-ecs.yml     -s AWS_ACCESS_KEY_ID=test     -s AWS_SECRET_ACCESS_KEY=test     -s AWS_DEFAULT_REGION=us-east-1     -s AWS_ENDPOINT_URL=http://host.docker.internal:4566     -P ubuntu-latest=ghcr.io/catthehacker/ubuntu:act-latest    --input environment=dev

act -W .github/workflows/deploy-consumer-to-eks.yml     -s AWS_ACCESS_KEY_ID=test     -s AWS_SECRET_ACCESS_KEY=test     -s AWS_DEFAULT_REGION=us-east-1     -s AWS_ENDPOINT_URL=http://host.docker.internal:4566     -P ubuntu-latest=ghcr.io/catthehacker/ubuntu:full-latest    --input environment=dev --reuse

export AWS_ACCESS_KEY_ID=test
export AWS_SECRET_ACCESS_KEY=test
export AWS_DEFAULT_REGION=us-east-1

ITERATOR=$(aws kinesis get-shard-iterator \
  --stream-name dev-obd-ii-telemetry \
  --shard-id shardId-000000000000 \
  --shard-iterator-type TRIM_HORIZON \
  --region us-east-1 \
  --endpoint-url http://localhost:4566 \
  --query "ShardIterator" \
  --output text)


aws kinesis get-records \
  --shard-iterator "$ITERATOR" \
  --region us-east-1 \
  --endpoint-url http://localhost:4566


# 1. Remove the crashed container and clean up the temporary db file
docker rm -f floci-eks-dev-obd-ii-eks
rm -f /tmp/k3s-state.db

# 2. Delete the stale cluster record in Floci
aws eks delete-cluster \
  --name dev-obd-ii-eks \
  --endpoint-url http://localhost:4566


aws eks create-cluster \
  --name dev-obd-ii-eks \
  --role-arn arn:aws:iam::000000000000:role/dev-eks-cluster-role \
  --resources-vpc-config subnetIds=subnet-6d20a481,subnet-4d8f56db,subnet-fc9b6dee,subnet-10023e6e,endpointPublicAccess=true,endpointPrivateAccess=true,publicAccessCidrs=0.0.0.0/0 \
  --tags Environment=dev,Name=dev-obd-ii-eks \
  --region us-east-1 \
  --endpoint-url http://localhost:4566

kubectl delete node 82c49b7b5c07

kubectl delete pods stream-consumer-stream-consumer-8577747d75-c2b82 -n telemetry

kubectl create secret docker-registry floci-ecr --namespace telemetry --docker-server="000000000000.dkr.ecr.us-east-1.localhost:4566" --docker-username=AWS --docker-password=floci --dry-run=client -o yaml | kubectl apply -f -

kubectl set image deployment/stream-consumer-stream-consumer stream-consumer="000000000000.dkr.ecr.us-east-1.localhost:4566/dev-obd-ii-stream-consumer:24f8a20adb8edf42a87a79920b1d1fa1bd0daaa7" --namespace telemetry

ecr_repository_url = "000000000000.dkr.ecr.***.localhost:5100/dev-obd-ii-replay-engine"
ecs_cluster_name = "obd-ii-replay-cluster"
ecs_service_name = "dev-obd-ii-replay-engine-service"
ecs_tasks_security_group_id = "sg-5f6e71ef7cf93a2e2"
eks_cluster_certificate_authority_data = <sensitive>
eks_cluster_endpoint = "https://localhost:6500"
eks_cluster_name = "dev-obd-ii-eks"
internet_gateway_id = "igw-5f337815"
kinesis_stream_arn = "arn:aws:kinesis:***:000000000000:stream/dev-obd-ii-telemetry"
kinesis_stream_name = "dev-obd-ii-telemetry"
mq_broker_endpoints = tolist([
  "amqp://172.18.0.5:5672",
])
mq_security_group_id = "sg-58cf235f1b60f4ba6"
nat_gateway_ids = [
  "nat-3962c7ddf7e473f9f",
  "nat-3d65a7df25c7b2058",
]
private_subnet_ids = [
  "subnet-6d20a481",
  "subnet-fc9b6dee",
]
public_subnet_ids = [
  "subnet-4d8f56db",
  "subnet-10023e6e",
]
s3_endpoint_id = "vpce-8231369b8807d3009"
sqs_queue_url = "http://localhost:4566/000000000000/dev-obd-ii-faulty-payloads"
stream_consumer_ecr_repository_url = "000000000000.dkr.ecr.***.localhost:5100/dev-obd-ii-stream-consumer"
vpc_id = "vpc-4ed9b755"

## Floci EKS consumer deployment

Run the Terraform and consumer deployment workflows on a Linux self-hosted GitHub Actions runner. The runner needs Docker, AWS CLI, Terraform, `kubectl`, Helm, network access to Floci on ports 4566/5100, and access to the Floci EKS Kubernetes API endpoint. Apply Terraform before running the consumer workflow so the EKS cluster, managed node group, and ECR repository exist.

The consumer workflow builds `apps/consumer`, pushes the image to Floci ECR, installs KEDA, creates the registry and scaler credential secrets in the `telemetry` namespace, and upgrades `helm/stream-consumer`. Floci must implement the EKS APIs and return a Kubernetes API endpoint reachable from that runner for the workflow to complete.

Terraform creates the Kinesis stream with four shards by default. The consumer workflow reads Terraform's `kinesis_shard_count` output and uses it as KEDA's `maxReplicaCount`, keeping the shard and replica ceilings aligned. KCL maintains shared shard leases and checkpoints in DynamoDB, so one pod can own all shards at low load and hand leases to additional pods as KEDA scales. Floci does not emit Kinesis's AWS-managed `AWS/Kinesis` metrics, so each consumer publishes its own `millis_behind_latest` value every 30 seconds to the custom `ConnectedVehicles/Kinesis` namespace. KEDA reads that metric using the stream and consumer dimensions; this avoids a Lambda and does not rely on the supervisor's independent Kinesis iterator. The consumer's AWS identity needs `cloudwatch:PutMetricData`, and KEDA's identity needs `cloudwatch:GetMetricData`. The default target is 60 seconds, with a minimum of one pod. Applying Terraform to an already-running one-shard stream changes its shard count; create the stream with the desired count before deploying the scaled consumer to avoid a later reshard.

Container Insights alarms expect `pod_cpu_utilization` and `pod_memory_utilization` metrics for the configured EKS cluster and namespace; a metrics agent must publish those metrics to Floci before the alarms can transition.

Set `TF_VAR_incident_webhook_url` and `TF_VAR_incident_webhook_api_key` when applying Terraform to enable authenticated EventBridge delivery to the HTTP adapter. Leave both unset to create the alarms/rule without an external target. Do not commit the API key or Terraform state.

