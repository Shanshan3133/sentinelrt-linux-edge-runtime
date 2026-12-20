import sys
from pathlib import Path
import tempfile
import unittest
from sentinelrt.supervisor import supervise


@unittest.skipUnless(sys.platform == "linux", "Linux process groups required")
class SupervisorTests(unittest.TestCase):
    def run_child(self, code, **kwargs):
        return supervise([sys.executable, "-u", "-c", code], heartbeat_timeout=.4,
                         run_timeout=3, **kwargs)

    def test_normal_exit(self):
        result = self.run_child('print(\'{"type":"heartbeat"}\'); print(\'{"type":"result"}\')', restarts=0)
        self.assertTrue(result["success"])

    def test_crash_exhausts_restart_budget(self):
        result = self.run_child("raise SystemExit(3)", restarts=2)
        self.assertFalse(result["success"])
        self.assertEqual(len(result["attempts"]), 3)

    def test_hang_is_killed(self):
        result = self.run_child("import time; time.sleep(30)", restarts=0)
        self.assertEqual(result["attempts"][0]["reason"], "heartbeat_timeout")
        self.assertLess(result["attempts"][0]["elapsed_s"], 2)

    def test_invalid_json_fails(self):
        result = self.run_child("print('not json')", restarts=0)
        self.assertFalse(result["success"])

    def test_heartbeat_cannot_bypass_run_timeout(self):
        result = supervise([sys.executable, "-u", "-c",
            'import time\nwhile True:\n print(\'{"type":"heartbeat"}\',flush=True); time.sleep(.03)'],
            heartbeat_timeout=.3, run_timeout=.4, restarts=0)
        self.assertEqual(result["attempts"][0]["reason"], "run_timeout")

    def test_transient_failure_recovers_on_next_attempt(self):
        with tempfile.TemporaryDirectory() as directory:
            flag = str(Path(directory) / "failed-once")
            code = ("from pathlib import Path\n"
                    f"flag=Path({flag!r})\n"
                    "if not flag.exists():\n flag.write_text('failed'); raise SystemExit(1)\n"
                    "print('{\"type\":\"heartbeat\"}')\nprint('{\"type\":\"result\"}')")
            result = supervise([sys.executable, "-u", "-c", code], heartbeat_timeout=2,
                               run_timeout=5, restarts=1)
            self.assertTrue(result["success"], result)
            self.assertEqual(len(result["attempts"]), 2)
