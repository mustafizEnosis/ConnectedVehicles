#!/bin/sh
set -eu

cat > /tmp/kcl.properties <<EOF
executableName = /app/stream_consumer.py
streamName = ${KINESIS_STREAM_NAME:-dev-obd-ii-telemetry}
applicationName = ${KCL_APPLICATION_NAME:-dev-obd-ii-stream-consumer}
regionName = ${AWS_REGION:-us-east-1}
initialPositionInStream = ${KCL_INITIAL_POSITION:-LATEST}
idleTimeBetweenReadsInMillis = ${KCL_IDLE_TIME_BETWEEN_READS_IN_MILLIS:-1000}
AwsCredentialsProvider = DefaultCredentialsProvider
processingLanguage = python/3.12
EOF

CMD=$(amazon_kclpy_helper.py \
    --print_command \
    -j /usr/bin/java \
    -p /tmp/kcl.properties
)

exec $CMD