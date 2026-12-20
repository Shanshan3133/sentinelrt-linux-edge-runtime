import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
from sentinelrt.update import apply_update, read_state, recover


class ManagedUpdateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name); self.root = self.base / "device"
        self.artifact = self.base / "payload"; self.artifact.write_bytes(b"app")
        self.manifest = self.base / "manifest.json"
        self.signature = self.base / "manifest.sig"; self.signature.write_bytes(b"sig")
        self.key = self.base / "key.pem"
        self.service = Mock()

    def apply(self, version):
        self.manifest.write_text(json.dumps({"schema": 1, "version": version, "size": 3,
            "sha256": hashlib.sha256(b"app").hexdigest()}))
        with patch("sentinelrt.update.verify_signature"), patch("sentinelrt.update.run_health"):
            return apply_update(self.root, self.artifact, self.manifest, self.signature, self.key,
                                ["health"], service=self.service)

    def test_service_trial_before_commit(self):
        self.assertEqual(self.apply(1)["active"], "B")
        self.service.stop.assert_called_with("B")
        self.service.start.assert_called_once_with("B")
        self.service.observe.assert_called_once()

    def test_failed_service_restores_previous(self):
        self.apply(1)
        self.service.observe.side_effect = RuntimeError("unhealthy")
        with self.assertRaises(RuntimeError): self.apply(2)
        self.service.restore.assert_called_with("A", "B", True)
        self.assertEqual(read_state(self.root)["active"], "B")
        self.assertIsNone(read_state(self.root)["pending"])

    def test_failed_restore_preserves_pending_for_boot_recovery(self):
        self.apply(1)
        self.service.observe.side_effect = RuntimeError("unhealthy")
        self.service.restore.side_effect = RuntimeError("systemd unavailable")
        with self.assertRaises(RuntimeError): self.apply(2)
        self.assertTrue(read_state(self.root)["pending"]["managed"])
        with self.assertRaises(ValueError): recover(self.root)
        self.service.restore.side_effect = None
        self.service.observe.side_effect = None
        self.assertEqual(recover(self.root, self.service)["active"], "B")
