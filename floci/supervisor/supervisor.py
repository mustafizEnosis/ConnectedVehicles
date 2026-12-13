import json
import logging
import os
import queue
import re
import threading
import time
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from typing import Any


LOG = logging.getLogger("floci-supervisor")
WAITING_FAILURE_REASONS = {"CrashLoopBackOff", "ErrImagePull", "ImagePullBackOff"}
KUBELET_PROXY_RE = re.compile(r"(502|proxy error).*(10250|containerLogs)|(10250|containerLogs).*(502|proxy error)", re.I)


def parse_timestamp(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str) and value:
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None

    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def pipeline_lag_seconds(
    kinesis_latest: datetime | None, dynamodb_latest: datetime | None
) -> float | None:
    if kinesis_latest is None or dynamodb_latest is None:
        return None
    return (kinesis_latest - dynamodb_latest).total_seconds()


def pipeline_is_stalled(
    kinesis_latest: datetime | None,
    dynamodb_latest: datetime | None,
    now: datetime,
    threshold_seconds: int,
    source_freshness_seconds: int,
) -> bool:
    if kinesis_latest is None:
        return False
    source_age = (now - kinesis_latest).total_seconds()
    lag = pipeline_lag_seconds(kinesis_latest, dynamodb_latest)
    return (
        source_age <= source_freshness_seconds
        and (lag is None or lag > threshold_seconds)
    )


def container_is_watched(name: str) -> bool:
    return name == "floci" or name.startswith("floci-eks-")


def stable_conditions(conditions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    fields = ("type", "status", "reason", "message")
    return [{field: condition[field] for field in fields if field in condition} for condition in conditions]


def _json_log(level: int, event: str, **fields: Any) -> None:
    payload = {
        "time": datetime.now(timezone.utc).isoformat(),
        "event": event,
        **fields,
    }
    LOG.log(level, json.dumps(payload, default=str, sort_keys=True))


class IncidentTracker:
    def __init__(self) -> None:
        self.active: dict[str, dict[str, Any]] = {}

    def update(self, findings: list[dict[str, Any]]) -> None:
        current = {finding["key"]: finding for finding in findings}
        for key, finding in current.items():
            if key not in self.active or self.active[key] != finding:
                _json_log(logging.WARNING, "incident", **finding)
        for key in self.active.keys() - current.keys():
            _json_log(logging.INFO, "resolved", incident_key=key)
        self.active = current


def _exec_json(container: Any, args: list[str]) -> dict[str, Any]:
    result = container.exec_run(["/bin/kubectl", *args])
    if result.exit_code != 0:
        output = result.output.decode("utf-8", errors="replace")
        raise RuntimeError(f"kubectl {' '.join(args)} exited {result.exit_code}: {output[-1000:]}")
    return json.loads(result.output)


class KubernetesWatcher:
    def __init__(self, client: Any, container_name: str, namespace: str, network_name: str) -> None:
        self.client = client
        self.container_name = container_name
        self.namespace = namespace
        self.network_name = network_name

    def check(self) -> list[dict[str, Any]]:
        try:
            control_plane = self.client.containers.get(self.container_name)
        except self.client.errors.NotFound:
            return [{
                "key": "k8s-control-plane-missing",
                "summary": f"K3s container {self.container_name} is missing",
            }]

        if control_plane.status != "running":
            control_plane.reload()
        if control_plane.status != "running":
            return [{
                "key": "k8s-control-plane-stopped",
                "summary": f"K3s container {self.container_name} is {control_plane.status}",
            }]

        nodes = _exec_json(control_plane, ["get", "nodes", "-o", "json"])
        pods = _exec_json(control_plane, ["get", "pods", "-n", self.namespace, "-o", "json"])
        events = _exec_json(control_plane, ["get", "events", "-n", self.namespace, "-o", "json"])
        findings: list[dict[str, Any]] = []

        for node in nodes.get("items", []):
            name = node.get("metadata", {}).get("name", "unknown")
            for condition in node.get("status", {}).get("conditions", []):
                if condition.get("type") == "Ready" and condition.get("status") != "True":
                    findings.append({
                        "key": f"node-not-ready:{name}",
                        "summary": f"Node {name} is not Ready",
                        "reason": condition.get("reason"),
                        "message": condition.get("message"),
                        "node_ip": next(
                            (
                                address.get("address")
                                for address in node.get("status", {}).get("addresses", [])
                                if address.get("type") == "InternalIP"
                            ),
                            None,
                        ),
                    })

        for pod in pods.get("items", []):
            metadata = pod.get("metadata", {})
            pod_name = metadata.get("name", "unknown")
            statuses = (
                pod.get("status", {}).get("containerStatuses", [])
                + pod.get("status", {}).get("initContainerStatuses", [])
            )
            for status in statuses:
                waiting = status.get("state", {}).get("waiting", {})
                reason = waiting.get("reason")
                if reason in WAITING_FAILURE_REASONS:
                    findings.append({
                        "key": f"pod-waiting:{pod_name}:{status.get('name', 'unknown')}:{reason}",
                        "summary": f"Pod {pod_name} container {status.get('name')} is {reason}",
                        "message": waiting.get("message"),
                        "node": pod.get("spec", {}).get("nodeName"),
                    })

        warning_events = [
            {
                "reason": event.get("reason"),
                "message": event.get("message"),
                "object": event.get("involvedObject", {}).get("name"),
                "count": event.get("count"),
            }
            for event in events.get("items", [])
            if event.get("type") == "Warning"
        ][-20:]
        proxy_errors = self._recent_kubelet_proxy_errors(control_plane)
        if proxy_errors:
            findings.append({
                "key": "kubelet-proxy-502",
                "summary": "K3s logs contain recent kubelet proxy errors",
                "log_lines": proxy_errors,
            })

        if findings:
            findings.append({
                "key": "k8s-diagnostic-context",
                "summary": "Kubernetes diagnostic context",
                "nodes": [
                    {
                        "name": item.get("metadata", {}).get("name"),
                        "addresses": item.get("status", {}).get("addresses", []),
                        "conditions": stable_conditions(
                            item.get("status", {}).get("conditions", [])
                        ),
                    }
                    for item in nodes.get("items", [])
                ],
                "pods": [
                    {
                        "name": item.get("metadata", {}).get("name"),
                        "phase": item.get("status", {}).get("phase"),
                        "node": item.get("spec", {}).get("nodeName"),
                    }
                    for item in pods.get("items", [])
                ],
                "warning_events": warning_events,
                "docker_network": self._network_context(),
            })
        return findings

    @staticmethod
    def _recent_kubelet_proxy_errors(container: Any) -> list[str]:
        raw = container.logs(since=int(time.time()) - 120, tail=500, timestamps=True)
        lines = raw.decode("utf-8", errors="replace").splitlines()
        return [line[-1000:] for line in lines if KUBELET_PROXY_RE.search(line)][-10:]

    def _network_context(self) -> dict[str, Any]:
        try:
            network = self.client.networks.get(self.network_name)
            return {
                name: details.get("IPv4Address")
                for name, details in network.attrs.get("Containers", {}).items()
            }
        except self.client.errors.NotFound:
            return {"error": f"Docker network {self.network_name} is missing"}


class DockerWatcher:
    def __init__(self, client: Any) -> None:
        self.client = client
        self.events: queue.Queue[dict[str, Any]] = queue.Queue()

    def start(self) -> None:
        threading.Thread(target=self._watch_events, daemon=True, name="docker-events").start()

    def _watch_events(self) -> None:
        import docker

        while True:
            event_client = None
            try:
                event_client = docker.from_env()
                for event in event_client.events(
                    decode=True,
                    filters={"type": "container", "event": ["die", "restart"]},
                ):
                    self.events.put(event)
            except Exception:
                LOG.exception("Docker event stream failed; reconnecting")
                time.sleep(5)
            finally:
                if event_client is not None:
                    event_client.close()

    def check(self) -> list[dict[str, Any]]:
        findings = []
        while True:
            try:
                event = self.events.get_nowait()
            except queue.Empty:
                break
            attributes = event.get("Actor", {}).get("Attributes", {})
            name = attributes.get("name", "")
            action = event.get("Action", event.get("status", "unknown"))
            if container_is_watched(name):
                findings.append({
                    "key": f"docker-event:{event.get('id')}:{action}:{event.get('timeNano')}",
                    "summary": f"Watched container {name} emitted Docker event {action}",
                    "container": name,
                    "exit_code": attributes.get("exitCode"),
                    "time": event.get("time"),
                })

        try:
            containers = self.client.containers.list(all=True)
        except Exception as error:
            return findings + [{
                "key": "docker-container-list-error",
                "summary": "Could not inspect watched Docker containers",
                "error": str(error),
            }]

        for container in containers:
            if container_is_watched(container.name) and container.status != "running":
                findings.append({
                    "key": f"container-not-running:{container.name}",
                    "summary": f"Watched container {container.name} is {container.status}",
                    "container": container.name,
                    "status": container.status,
                })
        return findings


class PipelineWatcher:
    def __init__(
        self,
        endpoint_url: str,
        region: str,
        stream_name: str,
        table_name: str,
        threshold_seconds: int,
        source_freshness_seconds: int,
    ) -> None:
        import boto3

        self.kinesis = boto3.client(
            "kinesis", endpoint_url=endpoint_url, region_name=region,
            aws_access_key_id=os.environ.get("AWS_ACCESS_KEY_ID", "test"),
            aws_secret_access_key=os.environ.get("AWS_SECRET_ACCESS_KEY", "test"),
        )
        self.dynamodb = boto3.client(
            "dynamodb", endpoint_url=endpoint_url, region_name=region,
            aws_access_key_id=os.environ.get("AWS_ACCESS_KEY_ID", "test"),
            aws_secret_access_key=os.environ.get("AWS_SECRET_ACCESS_KEY", "test"),
        )
        self.stream_name = stream_name
        self.table_name = table_name
        self.threshold_seconds = threshold_seconds
        self.source_freshness_seconds = source_freshness_seconds
        self.iterators: dict[str, str] = {}
        self.iterators_initialized = False
        self.last_sequence_numbers: dict[str, str] = {}
        self.latest_kinesis: datetime | None = None
        self.records_observed = 0

    def _ensure_iterators(self) -> None:
        if self.iterators_initialized:
            return
        next_token = None
        shard_ids = []
        while True:
            params: dict[str, Any] = {"StreamName": self.stream_name}
            if next_token:
                params["NextToken"] = next_token
            response = self.kinesis.list_shards(**params)
            shard_ids.extend(shard["ShardId"] for shard in response.get("Shards", []))
            next_token = response.get("NextToken")
            if not next_token:
                break
        for shard_id in shard_ids:
            response = self.kinesis.get_shard_iterator(
                StreamName=self.stream_name,
                ShardId=shard_id,
                ShardIteratorType="TRIM_HORIZON",
            )
            self.iterators[shard_id] = response["ShardIterator"]
        self.iterators_initialized = True

    def _reset_expired_iterator(self, shard_id: str) -> None:
        sequence_number = self.last_sequence_numbers.get(shard_id)
        params: dict[str, Any] = {
            "StreamName": self.stream_name,
            "ShardId": shard_id,
            "ShardIteratorType": (
                "AFTER_SEQUENCE_NUMBER" if sequence_number else "TRIM_HORIZON"
            ),
        }
        if sequence_number:
            params["StartingSequenceNumber"] = sequence_number
        response = self.kinesis.get_shard_iterator(**params)
        self.iterators[shard_id] = response["ShardIterator"]
        _json_log(
            logging.WARNING,
            "kinesis_iterator_reset",
            shard_id=shard_id,
            resume_sequence=sequence_number,
        )

    def _read_kinesis(self) -> tuple[int, int | None]:
        self._ensure_iterators()
        observed = 0
        lags = []
        for shard_id, iterator in list(self.iterators.items()):
            try:
                response = self.kinesis.get_records(ShardIterator=iterator, Limit=10000)
            except Exception as error:
                error_code = getattr(error, "response", {}).get("Error", {}).get("Code")
                if error_code != "ExpiredIteratorException":
                    raise
                self._reset_expired_iterator(shard_id)
                continue
            records = response.get("Records", [])
            observed += len(records)
            for record in records:
                sequence_number = record.get("SequenceNumber")
                if sequence_number:
                    self.last_sequence_numbers[shard_id] = sequence_number
                arrival = parse_timestamp(record.get("ApproximateArrivalTimestamp"))
                if arrival and (self.latest_kinesis is None or arrival > self.latest_kinesis):
                    self.latest_kinesis = arrival
            lag = response.get("MillisBehindLatest")
            if lag is not None:
                lags.append(int(lag))
            next_iterator = response.get("NextShardIterator")
            if next_iterator:
                self.iterators[shard_id] = next_iterator
            else:
                del self.iterators[shard_id]
        self.records_observed += observed
        return observed, max(lags) if lags else None

    def _read_dynamodb(self) -> tuple[datetime | None, int]:
        latest = None
        item_count = 0
        params: dict[str, Any] = {
            "TableName": self.table_name,
            "ProjectionExpression": "#timestamp",
            "ExpressionAttributeNames": {"#timestamp": "timestamp"},
        }
        while True:
            response = self.dynamodb.scan(**params)
            item_count += response.get("Count", 0)
            for item in response.get("Items", []):
                attribute = item.get("timestamp", {})
                value = attribute.get("S") if isinstance(attribute, dict) else attribute
                timestamp = parse_timestamp(value)
                if timestamp and (latest is None or timestamp > latest):
                    latest = timestamp
            key = response.get("LastEvaluatedKey")
            if not key:
                break
            params["ExclusiveStartKey"] = key
        return latest, item_count

    def check(self) -> list[dict[str, Any]]:
        observed, millis_behind = self._read_kinesis()
        dynamodb_latest, item_count = self._read_dynamodb()
        now = datetime.now(timezone.utc)
        if not pipeline_is_stalled(
            self.latest_kinesis,
            dynamodb_latest,
            now,
            self.threshold_seconds,
            self.source_freshness_seconds,
        ):
            return []

        lag = pipeline_lag_seconds(self.latest_kinesis, dynamodb_latest)
        return [{
            "key": "kinesis-dynamodb-watermark-lag",
            "summary": "Recent Kinesis telemetry is ahead of the DynamoDB timestamp watermark",
            "kinesis_latest_arrival": self.latest_kinesis,
            "dynamodb_latest_timestamp": dynamodb_latest,
            "lag_seconds": round(lag, 1) if lag is not None else None,
            "threshold_seconds": self.threshold_seconds,
            "records_observed_this_poll": observed,
            "records_observed_since_start": self.records_observed,
            "kinesis_millis_behind_latest": millis_behind,
            "dynamodb_item_count": item_count,
            "note": (
                "This is a watermark-lag signal, not proof that a particular record was dropped. "
                "The vehicle table overwrites items by vehicle_id, so a flat item count is expected."
            ),
        }]


def main() -> None:
    log_file = os.environ.get(
        "SUPERVISOR_LOG_FILE", "/var/log/floci-supervisor/findings.log"
    )
    os.makedirs(os.path.dirname(log_file) or ".", exist_ok=True)
    logging.basicConfig(
        level=os.environ.get("LOG_LEVEL", "INFO"),
        format="%(levelname)s:%(name)s:%(message)s",
        handlers=[
            logging.StreamHandler(),
            RotatingFileHandler(
                log_file,
                maxBytes=10 * 1024 * 1024,
                backupCount=5,
                encoding="utf-8",
            ),
        ],
    )
    if os.environ.get("REMEDIATION_MODE", "observe") != "observe":
        raise RuntimeError("This supervisor build supports observe-only mode")

    import docker

    client = docker.from_env()
    tracker = IncidentTracker()
    docker_watcher = DockerWatcher(client)
    docker_watcher.start()
    k8s_watcher = KubernetesWatcher(
        client,
        os.environ.get("K3S_CONTAINER_NAME", "floci-eks-dev-obd-ii-eks"),
        os.environ.get("K8S_NAMESPACE", "telemetry"),
        os.environ.get("DOCKER_NETWORK_NAME", "floci_telemetry-net"),
    )
    pipeline_watcher = PipelineWatcher(
        os.environ.get("FLOCI_ENDPOINT_URL", "http://floci:4566"),
        os.environ.get("AWS_DEFAULT_REGION", "us-east-1"),
        os.environ.get("KINESIS_STREAM_NAME", "dev-obd-ii-telemetry"),
        os.environ.get("DYNAMODB_TABLE_NAME", "dev-obd-ii-vehicle-telemetry"),
        int(os.environ.get("PIPELINE_LAG_THRESHOLD_SECONDS", "60")),
        int(os.environ.get("PIPELINE_SOURCE_FRESHNESS_SECONDS", "300")),
    )
    poll_interval = max(5, int(os.environ.get("POLL_INTERVAL_SECONDS", "30")))
    _json_log(
        logging.INFO,
        "supervisor_started",
        remediation_mode="observe",
        poll_interval_seconds=poll_interval,
        kinesis_iterator_type="TRIM_HORIZON",
    )

    while True:
        findings = docker_watcher.check()
        try:
            findings.extend(k8s_watcher.check())
        except Exception as error:
            LOG.exception("Kubernetes watcher failed")
            findings.append({
                "key": "kubernetes-watcher-error",
                "summary": "Kubernetes state could not be collected",
                "error": str(error),
            })
        try:
            findings.extend(pipeline_watcher.check())
        except Exception as error:
            LOG.exception("Telemetry pipeline watcher failed")
            findings.append({
                "key": "pipeline-watcher-error",
                "summary": "Kinesis/DynamoDB state could not be collected",
                "error": str(error),
            })
        tracker.update(findings)
        time.sleep(poll_interval)


if __name__ == "__main__":
    main()
