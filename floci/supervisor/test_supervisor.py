import unittest
from datetime import datetime, timedelta, timezone

from supervisor import (
    PipelineWatcher,
    container_is_watched,
    parse_timestamp,
    pipeline_is_stalled,
    pipeline_lag_seconds,
    stable_conditions,
)


class SupervisorHelpersTests(unittest.TestCase):
    def test_parse_timestamp_accepts_utc_and_zulu_strings(self):
        self.assertEqual(
            parse_timestamp("2026-11-15T00:00:00Z"),
            datetime(2026, 11, 15, tzinfo=timezone.utc),
        )
        self.assertIsNone(parse_timestamp("not-a-timestamp"))

    def test_pipeline_lag_requires_both_watermarks(self):
        now = datetime.now(timezone.utc)
        self.assertIsNone(pipeline_lag_seconds(now, None))
        self.assertEqual(pipeline_lag_seconds(now, now - timedelta(seconds=90)), 90)

    def test_pipeline_alert_requires_recent_kinesis_and_lag_over_threshold(self):
        now = datetime.now(timezone.utc)
        recent = now - timedelta(seconds=90)
        self.assertTrue(pipeline_is_stalled(recent, now - timedelta(seconds=180), now, 60, 300))
        self.assertFalse(pipeline_is_stalled(recent, now - timedelta(seconds=120), now, 60, 300))
        self.assertFalse(
            pipeline_is_stalled(now - timedelta(seconds=600), now - timedelta(seconds=900), now, 60, 300)
        )
        self.assertTrue(pipeline_is_stalled(recent, None, now, 60, 300))

    def test_container_filter_is_limited_to_floci_and_eks(self):
        self.assertTrue(container_is_watched("floci"))
        self.assertTrue(container_is_watched("floci-eks-dev"))
        self.assertFalse(container_is_watched("floci-ui"))
        self.assertFalse(container_is_watched("unrelated-container"))

    def test_stable_conditions_ignore_changing_heartbeat_timestamps(self):
        condition = {
            "type": "Ready",
            "status": "False",
            "reason": "KubeletNotReady",
            "message": "kubelet is not posting ready status",
            "lastHeartbeatTime": "2026-11-15T00:00:00Z",
            "lastTransitionTime": "2026-11-14T23:00:00Z",
        }
        self.assertEqual(
            stable_conditions([condition]),
            [{
                "type": "Ready",
                "status": "False",
                "reason": "KubeletNotReady",
                "message": "kubelet is not posting ready status",
            }],
        )

    def test_expired_iterator_resumes_after_last_sequence_number(self):
        class KinesisClient:
            def __init__(self):
                self.request = None

            def get_shard_iterator(self, **params):
                self.request = params
                return {"ShardIterator": "refreshed-iterator"}

        watcher = PipelineWatcher.__new__(PipelineWatcher)
        watcher.kinesis = KinesisClient()
        watcher.stream_name = "telemetry"
        watcher.last_sequence_numbers = {"shard-1": "123"}
        watcher.iterators = {"shard-1": "expired-iterator"}

        watcher._reset_expired_iterator("shard-1")

        self.assertEqual(watcher.iterators["shard-1"], "refreshed-iterator")
        self.assertEqual(
            watcher.kinesis.request,
            {
                "StreamName": "telemetry",
                "ShardId": "shard-1",
                "ShardIteratorType": "AFTER_SEQUENCE_NUMBER",
                "StartingSequenceNumber": "123",
            },
        )


if __name__ == "__main__":
    unittest.main()
