"""Root-only real systemd slot deployment. Never runs without explicit opt-in."""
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
import uuid
from sentinelrt.service import SystemdSlots
from sentinelrt.update import apply_update, recover

BINARY = Path(os.environ.get("SENTINEL_BINARY", "build/sentinel-runtime")).resolve()


@unittest.skipUnless(sys.platform == "linux" and os.environ.get("SENTINEL_SYSTEMD") == "1",
                     "set SENTINEL_SYSTEMD=1 as root on disposable systemd VM")
class SystemdDeploymentTests(unittest.TestCase):
    def test_real_slot_activation_health_and_rollback(self):
        self.assertEqual(os.geteuid(), 0)
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory); root = base / "device"
            unit = "sentinelrt-test-" + uuid.uuid4().hex[:10]
            template = Path("/run/systemd/system") / f"{unit}@.service"
            template.write_text(f"""[Unit]
Description=Disposable SentinelRT integration test
[Service]
Type=simple
WorkingDirectory={Path.cwd()}
ExecStart={sys.executable} -m sentinelrt.agent --root {root} --slot %i
KillMode=control-group
TimeoutStopSec=5
MemoryMax=256M
TasksMax=128
""")
            subprocess.run(["systemctl", "daemon-reload"], check=True)
            manager = SystemdSlots(root, unit, startup_timeout=5, observe_seconds=.5)
            private, public = base / "private.pem", base / "public.pem"
            for command in (["openssl", "genpkey", "-algorithm", "ED25519", "-out", str(private)],
                            ["openssl", "pkey", "-in", str(private), "-pubout", "-out", str(public)]):
                subprocess.run(command, check=True, capture_output=True)

            def deploy(version, payload, interrupt=False):
                artifact, manifest, signature = base / "payload", base / "manifest.json", base / "manifest.sig"
                artifact.write_bytes(payload)
                manifest.write_text(json.dumps({"schema": 1, "version": version, "size": len(payload),
                    "sha256": hashlib.sha256(payload).hexdigest()}))
                subprocess.run(["openssl", "pkeyutl", "-sign", "-inkey", str(private), "-rawin",
                                "-in", str(manifest), "-out", str(signature)], check=True, capture_output=True)
                if interrupt:
                    updater = subprocess.Popen([sys.executable, "-m", "sentinelrt.cli", "update",
                        "--root", str(root), "--artifact", str(artifact), "--manifest", str(manifest),
                        "--signature", str(signature), "--public-key", str(public), "--service-unit", unit,
                        "--", sys.executable, "-c", "pass"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    try:
                        deadline = time.monotonic() + 20
                        while not manager.healthy("A", hashlib.sha256(payload).hexdigest()):
                            if updater.poll() is not None or time.monotonic() > deadline:
                                self.fail("candidate trial did not become interruptible")
                            time.sleep(.05)
                        updater.kill(); updater.wait(timeout=5)
                    finally:
                        if updater.poll() is None: updater.kill()
                        updater.wait(timeout=5)
                    self.assertIsNotNone(json.loads((root / "state.json").read_text())["pending"])
                    return recover(root, manager)
                return apply_update(root, artifact, manifest, signature, public,
                                    [sys.executable, "-c", "pass"], service=manager)

            try:
                self.assertEqual(deploy(1, BINARY.read_bytes())["active"], "B")
                self.assertTrue(manager.healthy("B", hashlib.sha256(BINARY.read_bytes()).hexdigest()))
                self.assertEqual(deploy(2, BINARY.read_bytes(), interrupt=True)["active"], "B")
                with self.assertRaises(RuntimeError):
                    deploy(2, b"#!/bin/sh\nexit 1\n")
                self.assertEqual(recover(root, manager)["active"], "B")
                self.assertTrue(manager.healthy("B", hashlib.sha256(BINARY.read_bytes()).hexdigest()))
                self.assertEqual(deploy(3, BINARY.read_bytes())["active"], "A")
            finally:
                manager.stop("A"); manager.stop("B")
                subprocess.run(["systemctl", "reset-failed", f"{unit}@A.service", f"{unit}@B.service"],
                               capture_output=True)
                template.unlink()
                subprocess.run(["systemctl", "daemon-reload"], check=True)
