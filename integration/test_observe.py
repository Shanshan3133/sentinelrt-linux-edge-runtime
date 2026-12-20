import os
from pathlib import Path
import sys
import unittest
from sentinelrt.observe import observe_ebpf, observe_perf

BINARY = os.environ.get("SENTINEL_BINARY", "build/sentinel-runtime")


@unittest.skipUnless(sys.platform == "linux" and os.environ.get("SENTINEL_OBSERVABILITY") == "1",
                     "set SENTINEL_OBSERVABILITY=1 with perf/BPF privileges")
class ObservationTests(unittest.TestCase):
    def test_perf_records_software_counters(self):
        result = observe_perf([BINARY, "--tasks", "1000", "--work-us", "10"])
        self.assertEqual(len(result["counters"]), 4)
        self.assertIn('"type":"result"', result["stdout"])

    def test_bpf_scheduler_records_events(self):
        result = observe_ebpf([BINARY, "--tasks", "10000", "--work-us", "20"])
        self.assertIn('"type":"result"', result["stdout"])
        maps = [event for event in result["events"] if event.get("type") in {"map", "hist"}]
        self.assertTrue(maps, "no scheduler histogram produced")
