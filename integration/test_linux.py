"""Real subprocess, TCP and benchmark tests (unprivileged Linux)."""
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time
import unittest
from sentinelrt.benchmark import run_benchmark
from sentinelrt.supervisor import supervise

BINARY = os.environ.get("SENTINEL_BINARY", "build/sentinel-runtime")
NET = os.environ.get("SENTINEL_NET", "build/sentinel-net")


@unittest.skipUnless(sys.platform == "linux" and Path(BINARY).exists(), "build Linux binaries first")
class LinuxIntegration(unittest.TestCase):
    def test_rss_excludes_high_memory_launcher(self):
        binary = str(Path(BINARY).resolve())
        code = ("import os\nreserve=bytearray(64*1024*1024)\n"
                f"os.execv({binary!r}, [{binary!r}, '--tasks', '1000', '--work-us', '10'])")
        run = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                             check=True, timeout=15)
        result = next(json.loads(line) for line in run.stdout.splitlines() if '"type":"result"' in line)
        self.assertEqual(result["rss_source"], "proc_vmhwm")
        self.assertGreater(result["process_maxrss_kib"], 64 * 1024)
        self.assertLess(result["rss_kib"], 32 * 1024)

    def test_sigterm_drains_accepted_tasks(self):
        process = subprocess.Popen([BINARY, "--tasks", "100000", "--capacity", "8", "--work-us", "1000"],
                                   stdout=subprocess.PIPE, text=True)
        try:
            self.assertIn('"type":"heartbeat"', process.stdout.readline())
            process.terminate()
            output, _ = process.communicate(timeout=5)
            final = [json.loads(line) for line in output.splitlines() if '"type":"result"' in line]
            self.assertEqual(process.returncode, 130)
            self.assertEqual(len(final), 1)
            self.assertLess(final[0]["tasks"], 100000)
        finally:
            if process.poll() is None: process.kill()
            process.wait(timeout=5)
            process.stdout.close()
    def test_real_runtime_metrics(self):
        report = run_benchmark(BINARY, runs=3, warmup=1, tasks=1000, work_us=10)
        self.assertGreater(report["median"]["throughput_tps"], 0)
        self.assertEqual(report["runs"][0]["tasks"], 1000)

    def test_runtime_under_supervisor(self):
        result = supervise([BINARY, "--tasks", "1000"], restarts=0)
        self.assertTrue(result["success"], result)

    def test_crash_and_hang_faults(self):
        for fault in ("crash", "hang"):
            result = supervise([BINARY, "--tasks", "1000", "--fault", fault, "--fault-after", "100"],
                               restarts=1, heartbeat_timeout=.5, run_timeout=5)
            self.assertFalse(result["success"])
            self.assertEqual(len(result["attempts"]), 2)
            if fault == "hang":
                self.assertTrue(all(a["reason"] == "heartbeat_timeout" for a in result["attempts"]))

    @unittest.skipUnless(Path(NET).exists(), "build sentinel-net first")
    def test_tcp_echo(self):
        with socket.socket() as reserve:
            reserve.bind(("127.0.0.1", 0)); port = reserve.getsockname()[1]
        process = subprocess.Popen([NET, "tcp", str(port)])
        try:
            deadline = time.monotonic() + 3
            while True:
                try:
                    connection = socket.create_connection(("127.0.0.1", port), timeout=.5)
                    break
                except OSError:
                    if time.monotonic() > deadline: raise
                    time.sleep(.05)
            with connection:
                connection.sendall(b"sentinel-can-gateway")
                self.assertEqual(connection.recv(4096), b"sentinel-can-gateway")
        finally:
            process.terminate(); process.wait(timeout=3)
