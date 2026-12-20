"""Opt-in tests: preconfigured delegated cgroup and/or vcan required."""
import json
import os
from pathlib import Path
import selectors
import socket
import struct
import subprocess
import sys
import time
import unittest
from sentinelrt.supervisor import Cgroup, supervise
from sentinelrt.can import round_trip

PARENT = os.environ.get("SENTINEL_CGROUP_PARENT")
CAN = os.environ.get("SENTINEL_CAN_INTERFACE")
BINARY = os.environ.get("SENTINEL_BINARY", "build/sentinel-runtime")
NET = os.environ.get("SENTINEL_NET", "build/sentinel-net")


@unittest.skipUnless(sys.platform == "linux" and PARENT, "set delegated SENTINEL_CGROUP_PARENT")
class CgroupIntegration(unittest.TestCase):
    def test_limits_attachment_and_cleanup(self):
        group = Cgroup(PARENT, f"test-{os.getpid()}", memory_bytes=128 * 1024 * 1024,
                       cpu_quota=50000, pids=32)
        try:
            self.assertEqual((group.path / "memory.max").read_text().strip(), str(128 * 1024 * 1024))
            self.assertEqual((group.path / "cpu.max").read_text().strip(), "50000 100000")
            self.assertEqual((group.path / "pids.max").read_text().strip(), "32")
            run = subprocess.run([sys.executable, "-c", "print(open('/proc/self/cgroup').read())"],
                                 preexec_fn=group.attach, capture_output=True, text=True, check=True)
            self.assertIn(group.path.name, run.stdout)
        finally:
            group.close()
        self.assertFalse(group.path.exists())

    def test_runtime_isolated(self):
        result = supervise([BINARY, "--tasks", "1000"], cgroup_parent=PARENT,
                           pids=32, restarts=0, run_timeout=10)
        self.assertTrue(result["success"], result)

    def test_memory_limit_causes_observable_oom(self):
        group = Cgroup(PARENT, f"oom-{os.getpid()}", memory_bytes=32 * 1024 * 1024, pids=32)
        try:
            run = subprocess.run([sys.executable, "-c", "data=bytearray(256*1024*1024)"],
                                 preexec_fn=group.attach, capture_output=True, timeout=15)
            self.assertNotEqual(run.returncode, 0)
            events = dict(line.split() for line in (group.path / "memory.events").read_text().splitlines())
            self.assertGreaterEqual(int(events["oom_kill"]), 1)
        finally:
            group.close()

    def test_cpu_quota_causes_observable_throttling(self):
        group = Cgroup(PARENT, f"cpu-{os.getpid()}", cpu_quota=10000, pids=32)
        try:
            subprocess.run([sys.executable, "-c", "import time\nend=time.monotonic()+1\nwhile time.monotonic()<end: pass"],
                           preexec_fn=group.attach, timeout=15, check=True)
            stats = dict(line.split() for line in (group.path / "cpu.stat").read_text().splitlines())
            self.assertGreater(int(stats["nr_throttled"]), 0)
        finally:
            group.close()


@unittest.skipUnless(sys.platform == "linux" and CAN, "set SENTINEL_CAN_INTERFACE=vcan0")
class CanIntegration(unittest.TestCase):
    def test_round_trip_sequence_protocol(self):
        echo = subprocess.Popen([sys.executable, "-m", "sentinelrt.cli", "can-echo", "--interface", CAN],
                                stdout=subprocess.PIPE, text=True)
        try:
            selector = selectors.DefaultSelector()
            try:
                selector.register(echo.stdout, selectors.EVENT_READ)
                self.assertTrue(selector.select(timeout=5), "virtual ECU did not become ready")
                self.assertEqual(json.loads(echo.stdout.readline())["type"], "ready")
            finally:
                selector.close()
            result = round_trip(CAN, count=20, timeout=1)
            self.assertEqual(result["lost"], 0)
            self.assertGreater(result["p99_us"], 0)
        finally:
            echo.terminate(); echo.wait(timeout=3)
            echo.stdout.close()

    def test_can_frame_received(self):
        process = subprocess.Popen([NET, "can", CAN], stdout=subprocess.PIPE)
        try:
            import time
            time.sleep(.2)
            with socket.socket(socket.AF_CAN, socket.SOCK_RAW, socket.CAN_RAW) as sender:
                sender.bind((CAN,))
                sender.send(struct.pack("=IB3x8s", 0x123, 8, b"SENTINEL"))
            selector = selectors.DefaultSelector()
            try:
                selector.register(process.stdout, selectors.EVENT_READ)
                self.assertTrue(selector.select(timeout=3), "no CAN frame received")
                frame = json.loads(process.stdout.readline())
                self.assertEqual(frame, {"can_id": 0x123, "length": 8})
            finally:
                selector.close()
        finally:
            process.terminate(); process.wait(timeout=3); process.stdout.close()
