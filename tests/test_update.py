import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from sentinelrt.update import apply_update, atomic_json, initial_state, parse_manifest, recover


class UpdateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.root = self.base / "device"
        self.artifact = self.base / "app"
        self.artifact.write_bytes(b"candidate application\n")
        self.manifest = self.base / "manifest.json"
        self.signature = self.base / "manifest.sig"; self.signature.write_bytes(b"sig")
        self.key = self.base / "public.pem"
        self.write_manifest(1)

    def write_manifest(self, version):
        raw = self.artifact.read_bytes()
        self.manifest.write_text(json.dumps({"schema": 1, "version": version,
            "size": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}))

    def apply(self, health=None):
        return apply_update(self.root, self.artifact, self.manifest, self.signature, self.key,
                            health or [sys.executable, "-c", "import os; assert os.path.isfile(os.environ['SENTINEL_CANDIDATE'])"])

    @patch("sentinelrt.update.verify_signature")
    def test_commit_switches_slots_and_rejects_downgrade(self, _):
        state = self.apply(); self.assertEqual(state["active"], "B")
        self.assertEqual(state["max_version"], 1)
        with self.assertRaises(ValueError): self.apply()
        self.write_manifest(2)
        self.assertEqual(self.apply()["active"], "A")

    @patch("sentinelrt.update.verify_signature")
    def test_health_failure_rolls_back(self, _):
        self.apply(); self.write_manifest(2)
        with self.assertRaises(subprocess.CalledProcessError):
            self.apply([sys.executable, "-c", "raise SystemExit(1)"])
        state = recover(self.root)
        self.assertEqual(state["active"], "B")
        self.assertEqual(state["max_version"], 1)
        self.assertIsNone(state["pending"])

    @patch("sentinelrt.update.verify_signature")
    def test_health_timeout_rolls_back(self, _):
        with self.assertRaises(subprocess.TimeoutExpired):
            apply_update(self.root, self.artifact, self.manifest, self.signature, self.key,
                         [sys.executable, "-c", "import time; time.sleep(10)"], timeout=.05)
        self.assertEqual(recover(self.root)["active"], "A")

    @patch("sentinelrt.update.verify_signature")
    def test_corrupt_artifact_never_activated(self, _):
        self.artifact.write_bytes(b"tampered")
        with self.assertRaises(ValueError): self.apply()
        self.assertEqual(recover(self.root)["max_version"], 0)

    def test_interrupted_transaction_recovers_previous(self):
        state = initial_state()
        state["active"] = "B"
        state["pending"] = {"candidate": "B", "previous": "A"}
        atomic_json(self.root / "state.json", state)
        self.assertEqual(recover(self.root)["active"], "A")
        self.assertEqual(recover(self.root)["active"], "A")

    def test_manifest_is_strict(self):
        for raw in ('{}', '{"schema":1,"schema":2}', '[]',
                    json.dumps({"schema": True, "version": 1, "size": 1, "sha256": "a" * 64})):
            with self.assertRaises(ValueError): parse_manifest(raw)

    @unittest.skipUnless(shutil.which("openssl"), "OpenSSL not installed")
    def test_real_signature_and_tampering(self):
        private = self.base / "private.pem"
        for cmd in (["openssl", "genpkey", "-algorithm", "ED25519", "-out", str(private)],
                    ["openssl", "pkey", "-in", str(private), "-pubout", "-out", str(self.key)],
                    ["openssl", "pkeyutl", "-sign", "-inkey", str(private), "-rawin", "-in",
                     str(self.manifest), "-out", str(self.signature)]):
            subprocess.run(cmd, check=True, capture_output=True)
        self.assertEqual(self.apply()["active"], "B")
        self.write_manifest(2)  # Old signature must not authenticate a changed manifest.
        with self.assertRaises(subprocess.CalledProcessError): self.apply()
