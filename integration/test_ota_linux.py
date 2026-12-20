"""Real TLS, signing, executable staging, candidate execution and rollback."""
from functools import partial
import hashlib
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading
import unittest
from sentinelrt.ota import ota_update
from sentinelrt.update import recover

BINARY = Path(os.environ.get("SENTINEL_BINARY", "build/sentinel-runtime"))


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args): pass


@unittest.skipUnless(sys.platform == "linux" and BINARY.exists() and shutil.which("openssl"), "Linux binary + OpenSSL required")
class SignedTlsUpdateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name); self.release = self.base / "release"; self.release.mkdir()
        self.private = self.base / "private.pem"; self.public = self.base / "public.pem"
        self.cert, self.tlskey = self.base / "cert.pem", self.base / "tlskey.pem"
        for command in (
            ["openssl", "genpkey", "-algorithm", "ED25519", "-out", str(self.private)],
            ["openssl", "pkey", "-in", str(self.private), "-pubout", "-out", str(self.public)],
            ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1", "-subj", "/CN=localhost",
             "-addext", "subjectAltName=DNS:localhost,IP:127.0.0.1", "-keyout", str(self.tlskey), "-out", str(self.cert)]):
            subprocess.run(command, check=True, capture_output=True)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), partial(QuietHandler, directory=str(self.release)))
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(self.cert, self.tlskey)
        self.server.socket = context.wrap_socket(self.server.socket, server_side=True)
        thread = threading.Thread(target=self.server.serve_forever, daemon=True); thread.start()
        self.addCleanup(self.server.server_close); self.addCleanup(self.server.shutdown)
        self.url = f"https://localhost:{self.server.server_port}/"
        self.root = self.base / "device"

    def release_version(self, version):
        data = BINARY.read_bytes()
        (self.release / "payload").write_bytes(data)
        manifest = self.release / "manifest.json"
        manifest.write_text(json.dumps({"schema": 1, "version": version, "size": len(data),
                                       "sha256": hashlib.sha256(data).hexdigest()}))
        subprocess.run(["openssl", "pkeyutl", "-sign", "-inkey", str(self.private), "-rawin",
                        "-in", str(manifest), "-out", str(self.release / "manifest.sig")], check=True, capture_output=True)

    def update(self, health=None):
        return ota_update(self.root, self.url, self.public,
                          health or [sys.executable, "scripts/health_check.py"], ca_file=str(self.cert))

    def test_tls_candidate_execution_and_health_rollback(self):
        self.release_version(1)
        self.assertEqual(self.update()["active"], "B")
        self.release_version(2)
        with self.assertRaises(subprocess.CalledProcessError):
            self.update([sys.executable, "-c", "raise SystemExit(1)"])
        self.assertEqual(recover(self.root)["active"], "B")
        self.assertEqual(self.update()["active"], "A")

    def test_corrupt_payload_cannot_replace_committed_slot(self):
        self.release_version(1); self.update()
        self.release_version(2)
        data = bytearray((self.release / "payload").read_bytes()); data[-1] ^= 1
        (self.release / "payload").write_bytes(data)
        with self.assertRaises(ValueError): self.update()
        self.assertEqual(recover(self.root)["max_version"], 1)

    def test_tls_requires_trusted_certificate(self):
        self.release_version(1)
        with self.assertRaises(OSError):
            ota_update(self.root, self.url, self.public, ["health"])
