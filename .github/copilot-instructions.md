## AWS Toolkit Skill Overrides (Local Floci Mode)
- When an installed skill instructs you to call `aws___run_script` or other `aws___*` MCP tools, execute the equivalent command via the local `floci-aws` MCP server or Bash using `aws --endpoint-url http://localhost:4566 --region us-east-1`.
- When a skill instructs you to check CloudWatch Logs, CloudTrail, or EKS control plane events, inspect local Docker container logs (`docker logs`), K3s pod logs (`kubectl logs`), and `/var/log/pods` inside `floci-eks-dev-obd-ii-eks` instead.
mkdir -p .github
cat << 'EOF' > .github/copilot-instructions.md
# Local Floci & K3s Remediation Rules
- **AWS Emulator:** Always pass `--endpoint-url http://localhost:4566` and `--region us-east-1`. Never use real AWS credentials.
- **Docker Networking:** `floci`, `floci-ui`, `floci-ecr-registry`, and `floci-eks-dev-obd-ii-eks` must communicate over `floci_telemetry-net` (`172.18.0.0/16`).
- **502 Bad Gateway on `kubectl logs`:** Check `kubectl get nodes -o wide` vs `docker network inspect floci_telemetry-net`. If an old `NotReady` node IP (e.g., `172.18.0.3`) conflicts with `floci-ui`, delete the stale K8s node object rather than changing `floci-ui`'s IP. For doing that, you might need to delete the old cluster and recreate another one with same configuration and name.
- **Kinesis & DynamoDB Verification:** Always inspect Kinesis using `TRIM_HORIZON` (not `LATEST`) to verify historical backlog, and verify DynamoDB updates via sorted `timestamp` queries rather than unsorted `Scan`.
- **Approval Gate:** Never run `aws dynamodb delete-table`, `aws eks delete-cluster`, or `terraform apply -replace` without explicit human approval.
EOF