from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from sentinelrt.ota import ota_update, origin


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


class OtaTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        release = self.base / "release"; release.mkdir()
        (release / "manifest.json").write_text(json.dumps({"schema": 1, "version": 1,
            "size": 3, "sha256": "a" * 64}))
        (release / "manifest.sig").write_bytes(b"signature")
        (release / "payload").write_bytes(b"app")
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), partial(QuietHandler, directory=str(release)))
        thread = threading.Thread(target=self.server.serve_forever, daemon=True); thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.url = f"http://127.0.0.1:{self.server.server_port}/"

    def test_transport_policy(self):
        for url in ("http://example.com/", "file:///etc/passwd", "https://user:pass@example.com/", "https://example.com/?a=b"):
            with self.assertRaises(ValueError): origin(url)
        self.assertEqual(origin("https://example.com/releases/v1/"), ("https", "example.com", 443))

    @patch("sentinelrt.ota.apply_update")
    @patch("sentinelrt.ota.verify_signature")
    def test_local_download_stages_then_updates(self, verify, apply):
        def assert_staged(root, artifact, manifest, signature, public_key, health_command, **kwargs):
            self.assertEqual(artifact.read_bytes(), b"app")
            return {"active": "B"}
        apply.side_effect = assert_staged
        self.assertEqual(ota_update(self.base / "device", self.url, "key", ["health"], allow_local_http=True)["active"], "B")
        verify.assert_called_once()

    @patch("sentinelrt.ota.apply_update")
    @patch("sentinelrt.ota.verify_signature")
    def test_oversized_download_is_not_applied(self, verify, apply):
        (self.base / "release" / "payload").write_bytes(b"too large")
        with self.assertRaises(ValueError):
            ota_update(self.base / "device", self.url, "key", ["health"], allow_local_http=True)
        apply.assert_not_called()

    @patch("sentinelrt.ota.apply_update")
    @patch("sentinelrt.ota.verify_signature", side_effect=ValueError("bad signature"))
    def test_invalid_manifest_signature_stops_download(self, verify, apply):
        with self.assertRaises(ValueError):
            ota_update(self.base / "device", self.url, "key", ["health"], allow_local_http=True)
        apply.assert_not_called()
