"""Bounded HTTPS release retrieval followed by the signed A/B transaction."""
import math
import os
from pathlib import Path
import ssl
import tempfile
import time
from urllib.parse import urlsplit, urljoin
from urllib.request import HTTPRedirectHandler, HTTPSHandler, build_opener
from .update import apply_update, parse_manifest, verify_signature


def origin(url, allow_local_http=False):
    parts = urlsplit(url)
    if parts.username or parts.password or parts.fragment or parts.query or not parts.hostname:
        raise ValueError("release URL must have a host and no credentials/query/fragment")
    local_http = allow_local_http and parts.scheme == "http" and parts.hostname in {"127.0.0.1", "::1", "localhost"}
    if parts.scheme != "https" and not local_http:
        raise ValueError("HTTPS required; local HTTP is an explicit test-only option")
    return parts.scheme, parts.hostname, parts.port or (443 if parts.scheme == "https" else 80)


class SameOriginRedirect(HTTPRedirectHandler):
    def __init__(self, expected, allow_local_http):
        super().__init__()
        self.expected, self.allow_local_http = expected, allow_local_http

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if origin(newurl, self.allow_local_http) != self.expected:
            raise ValueError("cross-origin release redirect rejected")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(opener, url, destination, limit, timeout):
    deadline = time.monotonic() + timeout
    total = 0
    with opener.open(url, timeout=timeout) as response, Path(destination).open("wb") as stream:
        if response.status != 200:
            raise ValueError("release server must return HTTP 200")
        length = response.headers.get("Content-Length")
        if length is not None and (int(length) < 0 or int(length) > limit):
            raise ValueError("release response exceeds size limit")
        while True:
            if time.monotonic() > deadline:
                raise TimeoutError("release download deadline exceeded")
            chunk = response.read1(min(65536, limit - total + 1))
            if not chunk:
                break
            total += len(chunk)
            if total > limit:
                raise ValueError("release response exceeds size limit")
            stream.write(chunk)
        stream.flush(); os.fsync(stream.fileno())
    return total


def ota_update(root, release_url, public_key, health_command, *, timeout=30,
               health_timeout=10, allow_local_http=False, ca_file=None, service=None):
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("download timeout must be positive and finite")
    expected = origin(release_url, allow_local_http)
    base = release_url.rstrip("/") + "/"
    context = ssl.create_default_context(cafile=ca_file)
    opener = build_opener(SameOriginRedirect(expected, allow_local_http), HTTPSHandler(context=context))
    root = Path(root).resolve(); root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".download-", dir=root) as directory:
        directory = Path(directory)
        manifest, signature, artifact = (directory / name for name in ("manifest.json", "manifest.sig", "payload"))
        fetch(opener, urljoin(base, "manifest.json"), manifest, 65536, timeout)
        fetch(opener, urljoin(base, "manifest.sig"), signature, 4096, timeout)
        verify_signature(manifest, signature, public_key)
        metadata = parse_manifest(manifest.read_bytes())
        fetch(opener, urljoin(base, "payload"), artifact, metadata["size"], timeout)
        return apply_update(root, artifact, manifest, signature, public_key, health_command,
                            timeout=health_timeout, service=service)
