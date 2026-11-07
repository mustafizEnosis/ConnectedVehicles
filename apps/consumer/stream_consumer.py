import os
import time
import json
from decimal import Decimal
import boto3

AWS_REGION = os.getenv("AWS_REGION", "us-east-1")
AWS_ENDPOINT_URL = os.getenv("AWS_ENDPOINT_URL", "http://localhost:4566")
KINESIS_STREAM_NAME = os.getenv("KINESIS_STREAM_NAME", "dev-obd-ii-telemetry")
POLL_INTERVAL_SECONDS = float(os.getenv("POLL_INTERVAL_SECONDS", "1"))
DYNAMODB_TABLE_NAME = os.getenv("DYNAMODB_TABLE_NAME", "dev-obd-ii-vehicle-telemetry")

kinesis = boto3.client(
    "kinesis",
    region_name=AWS_REGION,
    endpoint_url=AWS_ENDPOINT_URL or None,
    aws_access_key_id=os.getenv("AWS_ACCESS_KEY_ID", "test"),
    aws_secret_access_key=os.getenv("AWS_SECRET_ACCESS_KEY", "test"),
)
dynamodb = boto3.resource(
    "dynamodb",
    region_name=AWS_REGION,
    endpoint_url=AWS_ENDPOINT_URL or None,
    aws_access_key_id=os.getenv("AWS_ACCESS_KEY_ID", "test"),
    aws_secret_access_key=os.getenv("AWS_SECRET_ACCESS_KEY", "test"),
)
vehicle_telemetry_table = dynamodb.Table(DYNAMODB_TABLE_NAME)

# 1. Fetch shard ID
response = kinesis.describe_stream(StreamName=KINESIS_STREAM_NAME)
shard_id = response["StreamDescription"]["Shards"][0]["ShardId"]

# 2. Get Shard Iterator from the beginning of retention
iterator_response = kinesis.get_shard_iterator(
    StreamName=KINESIS_STREAM_NAME,
    ShardId=shard_id,
    ShardIteratorType="TRIM_HORIZON"
)
shard_iterator = iterator_response["ShardIterator"]

print(f"Listening for records on {KINESIS_STREAM_NAME} ({shard_id})...")

# 3. Continuous poll loop
while shard_iterator:
    records_response = kinesis.get_records(ShardIterator=shard_iterator, Limit=10)
    records = records_response.get("Records", [])
    
    for r in records:
        partition_key = r.get("PartitionKey")
        telemetry = json.loads(r["Data"].decode("utf-8"), parse_float=Decimal)
        telemetry.setdefault("vehicle_id", partition_key)
        vehicle_telemetry_table.put_item(Item=telemetry)
        print(f"[DYNAMODB] Updated vehicle {telemetry['vehicle_id']} from Kinesis key {partition_key}")
        
    shard_iterator = records_response.get("NextShardIterator")
    time.sleep(POLL_INTERVAL_SECONDS)