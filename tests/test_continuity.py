from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "replication"))
from monitor import evaluate


class MonitorTests(unittest.TestCase):
    def test_idle_versus_disconnected(self):
        state = dict(state="standby_streaming", received_not_replayed_bytes=0, last_replay_utc=None)
        self.assertEqual(evaluate(state, "standby"), "OK")
        for reason in ("standby_disconnected", "standby_paused", "standby_stale", "standby_wrong_slot", "out_of_recovery"):
            self.assertNotEqual(evaluate(dict(state, state=reason), "standby"), "OK")

    def test_primary_alarms(self):
        state = dict(state="out_of_recovery", streaming_clients=1, reply_recent=True, sender_gap_bytes=0,
                     slot_state="reserved", slot_bytes_left=100000000, archive_error=False)
        self.assertEqual(evaluate(state, "primary"), "OK")
        for problem in (dict(streaming_clients=0), dict(reply_recent=False), dict(slot_state="lost"), dict(archive_error=True),
                        dict(slot_bytes_left=10), dict(sender_gap_bytes=None), dict(sender_gap_bytes=100000000)):
            self.assertNotEqual(evaluate(dict(state, **problem), "primary"), "OK")

    def test_corrupt_readings_are_never_green(self):
        state = dict(state="out_of_recovery", streaming_clients=1, reply_recent=True, sender_gap_bytes=0,
                     slot_state="reserved", slot_bytes_left=100000000, archive_error=False)
        for key in state:
            candidate = state.copy()
            candidate.pop(key)
            self.assertNotEqual(evaluate(candidate, "primary"), "OK", key)
        for bad in (-1, float("nan"), True, "0", None):
            self.assertNotEqual(evaluate(dict(state, sender_gap_bytes=bad), "primary"), "OK")
            self.assertNotEqual(evaluate(dict(state="standby_streaming", received_not_replayed_bytes=bad), "standby"), "OK")
        for key, bad in [("reply_recent", "false"), ("slot_bytes_left", "unknown"), ("streaming_clients", True)]:
            self.assertNotEqual(evaluate(dict(state, **{key: bad}), "primary"), "OK")
        self.assertNotEqual(evaluate([], "primary"), "OK")
