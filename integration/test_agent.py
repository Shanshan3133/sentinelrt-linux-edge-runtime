import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

BINARY = Path(os.environ.get("SENTINEL_BINARY", "build/sentinel-runtime"))


@unittest.skipUnless(sys.platform == "linux" and BINARY.exists(), "Linux runtime required")
class AgentIntegration(unittest.TestCase):
    def test_slot_workload_health_and_sigterm(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); slot = root / "slots/A"; slot.mkdir(parents=True)
            shutil.copy2(BINARY, slot / "payload")
            process = subprocess.Popen([sys.executable, "-m", "sentinelrt.agent", "--root", str(root), "--slot", "A"])
            try:
                deadline = time.monotonic() + 10
                while not (root / "health/A.json").exists():
                    if time.monotonic() >= deadline:
                        self.fail("agent failed to publish health")
                    time.sleep(.05)
                health = json.loads((root / "health/A.json").read_text())
                self.assertTrue(health["success"])
                self.assertEqual(health["agent_pid"], process.pid)
                self.assertEqual(health["payload_sha256"], hashlib.sha256(BINARY.read_bytes()).hexdigest())
            finally:
                process.terminate(); process.wait(timeout=10)
            self.assertEqual(process.returncode, 0)
