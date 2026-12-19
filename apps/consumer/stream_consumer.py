#!/usr/bin/env python3

import json
import logging
import os
import sys
import time
from datetime import datetime, timezone
from decimal import Decimal

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from amazon_kclpy import kcl
from amazon_kclpy.v3 import processor


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
    stream=sys.stderr,
)
logger = logging.getLogger(__name__)

AWS_REGION = os.getenv("AWS_REGION", "us-east-1")
AWS_ENDPOINT_URL = os.getenv("AWS_ENDPOINT_URL", "http://localhost:4566") or None
KINESIS_STREAM_NAME = os.getenv("KINESIS_STREAM_NAME", "dev-obd-ii-telemetry")
KCL_APPLICATION_NAME = os.getenv(
    "KCL_APPLICATION_NAME", "dev-obd-ii-stream-consumer"
)
CLOUDWATCH_METRIC_NAMESPACE = os.getenv(
    "CLOUDWATCH_METRIC_NAMESPACE", "ConnectedVehicles/Kinesis"
)
KCL_INITIAL_POSITION = os.getenv("KCL_INITIAL_POSITION", "LATEST")
DYNAMODB_TABLE_NAME = os.getenv(
    "DYNAMODB_TABLE_NAME", "dev-obd-ii-vehicle-telemetry"
)
METRIC_PUBLISH_INTERVAL_SECONDS = 30

dynamodb = boto3.resource(
    "dynamodb",
    region_name=AWS_REGION,
    endpoint_url=AWS_ENDPOINT_URL,
    aws_access_key_id=os.getenv("AWS_ACCESS_KEY_ID", "test"),
    aws_secret_access_key=os.getenv("AWS_SECRET_ACCESS_KEY", "test"),
)
vehicle_telemetry_table = dynamodb.Table(DYNAMODB_TABLE_NAME)
cloudwatch = boto3.client(
    "cloudwatch",
    region_name=AWS_REGION,
    endpoint_url=AWS_ENDPOINT_URL,
    aws_access_key_id=os.getenv("AWS_ACCESS_KEY_ID", "test"),
    aws_secret_access_key=os.getenv("AWS_SECRET_ACCESS_KEY", "test"),
    config=Config(
        connect_timeout=2,
        read_timeout=3,
        retries={"max_attempts": 1},
    ),
)


class TelemetryRecordProcessor(processor.RecordProcessorBase):
    def __init__(self):
        self.shard_id = None
        self.last_metric_publish = 0.0

    def _publish_iterator_age(self, millis_behind_latest):
        now = time.monotonic()
        if now - self.last_metric_publish < METRIC_PUBLISH_INTERVAL_SECONDS:
            return
        self.last_metric_publish = now

        try:
            cloudwatch.put_metric_data(
                Namespace=CLOUDWATCH_METRIC_NAMESPACE,
                MetricData=[
                    {
                        "MetricName": "GetRecords.IteratorAgeMilliseconds",
                        "Dimensions": [
                            {"Name": "StreamName", "Value": KINESIS_STREAM_NAME},
                            {"Name": "ConsumerName", "Value": KCL_APPLICATION_NAME},
                        ],
                        "Timestamp": datetime.now(timezone.utc),
                        "Value": max(0, millis_behind_latest),
                        "Unit": "Milliseconds",
                    }
                ],
            )
        except (BotoCoreError, ClientError):
            logger.exception(
                "Failed to publish Kinesis iterator age metric stream=%s shard=%s",
                KINESIS_STREAM_NAME,
                self.shard_id,
            )

    def initialize(self, initialize_input):
        self.shard_id = initialize_input.shard_id
        logger.info("Assigned shard=%s", self.shard_id)

    def process_records(self, process_records_input):
        self._publish_iterator_age(process_records_input.millis_behind_latest)
        records = process_records_input.records
        if not records:
            logger.debug("No records received for shard=%s", self.shard_id)
            return

        logger.info(
            "Received record batch shard=%s count=%d",
            self.shard_id,
            len(records),
        )
        for record in records:
            try:
                telemetry = json.loads(
                    record.binary_data.decode("utf-8"), parse_float=Decimal
                )
                telemetry.setdefault("vehicle_id", record.partition_key)
            except (
                UnicodeDecodeError,
                json.JSONDecodeError,
                TypeError,
                AttributeError,
            ):
                logger.exception(
                    "Failed to decode record shard=%s sequence=%s",
                    self.shard_id,
                    record.sequence_number,
                )
                raise

            try:
                vehicle_telemetry_table.put_item(Item=telemetry)
            except (BotoCoreError, ClientError):
                logger.exception(
                    "DynamoDB write failed shard=%s sequence=%s",
                    self.shard_id,
                    record.sequence_number,
                )
                raise

            logger.info(
                "Stored record in DynamoDB shard=%s sequence=%s",
                self.shard_id,
                record.sequence_number,
            )

        logger.info(
            "Checkpointing shard=%s through sequence=%s",
            self.shard_id,
            records[-1].sequence_number,
        )
        process_records_input.checkpointer.checkpoint()
        logger.info(
            "Checkpoint succeeded shard=%s through sequence=%s",
            self.shard_id,
            records[-1].sequence_number,
        )

    def lease_lost(self, lease_lost_input):
        logger.warning("Lost shard lease shard=%s", self.shard_id)

    def shard_ended(self, shard_ended_input):
        logger.info("Shard ended shard=%s; checkpointing", self.shard_id)
        shard_ended_input.checkpointer.checkpoint()
        logger.info("Shard-end checkpoint succeeded shard=%s", self.shard_id)

    def shutdown_requested(self, shutdown_requested_input):
        logger.info(
            "Shutdown requested shard=%s; checkpointing", self.shard_id
        )
        shutdown_requested_input.checkpointer.checkpoint()
        logger.info("Shutdown checkpoint succeeded shard=%s", self.shard_id)


def main():
    logger.info(
        "Starting KCL consumer stream=%s application=%s region=%s "
        "endpoint=%s table=%s initial_position=%s",
        KINESIS_STREAM_NAME,
        KCL_APPLICATION_NAME,
        AWS_REGION,
        AWS_ENDPOINT_URL or "AWS default",
        DYNAMODB_TABLE_NAME,
        KCL_INITIAL_POSITION,
    )
    kcl.KCLProcess(TelemetryRecordProcessor()).run()
    logger.info("KCL consumer stopped")


if __name__ == "__main__":
    main()
