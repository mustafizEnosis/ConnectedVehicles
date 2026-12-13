# Floci supervisor

The supervisor runs in observe-only mode. It reports watched Docker container
exits/restarts, Kubernetes pod and node failures in `telemetry`, recent Kubelet
proxy errors, and a Kinesis-to-DynamoDB timestamp-watermark lag signal. It does
not restart, delete, or patch resources. The build hook is not included.

Start just the supervisor from the repository root:

```sh
docker compose -f floci/docker-compose.yml up -d supervisor
docker compose -f floci/docker-compose.yml logs -f supervisor
```

The supervisor writes the same output to the host file
`floci/supervisor/logs/findings.log` (rotated at 10 MiB, with five backups).
From the repository root, follow it with:

```sh
tail -f floci/supervisor/logs/findings.log
```

It starts when Floci has started, not when Floci is healthy, so it can report
Floci-related failures. The Docker socket is mounted read-only as requested, but
Docker API access through that socket remains effectively host-root-equivalent.
The implementation only uses Docker inspection/events and read-only `kubectl`
queries.

The pipeline check compares recent Kinesis arrivals with the newest DynamoDB
`timestamp`; a reported gap is a lag signal, not proof that an individual event
was dropped. The vehicle table overwrites records by `vehicle_id`, so its item
count is not a progress metric.
