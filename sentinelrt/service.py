"""Systemd slot activation with freshness-checked workload health."""
import json
import math
import hashlib
from pathlib import Path
import re
import subprocess
import time


class SystemdSlots:
    def __init__(self, root, unit="sentinelrt-slot", *, startup_timeout=30, observe_seconds=5):
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,100}", unit):
            raise ValueError("invalid systemd unit prefix")
        if not all(math.isfinite(v) for v in (startup_timeout, observe_seconds)) or startup_timeout <= 0 or observe_seconds < 0:
            raise ValueError("invalid health observation timing")
        self.root, self.unit = Path(root).resolve(), unit
        self.startup_timeout, self.observe_seconds = startup_timeout, observe_seconds

    def control(self, action, slot):
        if slot not in {"A", "B"}:
            raise ValueError("invalid service slot")
        return subprocess.run(["systemctl", action, f"{self.unit}@{slot}.service"],
                              check=True, capture_output=True, text=True, timeout=30)

    def stop(self, slot):
        self.control("stop", slot)

    def start(self, slot):
        self.control("start", slot)

    def healthy(self, slot, digest):
        try:
            pid = self.control("show", slot)  # Parse properties, never human status text.
            properties = dict(line.split("=", 1) for line in pid.stdout.splitlines() if "=" in line)
            health = json.loads((self.root / "health" / f"{slot}.json").read_text())
            age = time.time() - health["timestamp"]
            return (properties.get("ActiveState") == "active" and
                    properties.get("MainPID") == str(health["agent_pid"]) and
                    health["payload_sha256"] == digest and health["success"] is True and
                    0 <= age < 10)
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
            return False

    def observe(self, slot, digest):
        deadline = time.monotonic() + self.startup_timeout
        while not self.healthy(slot, digest):
            if time.monotonic() >= deadline:
                raise RuntimeError("candidate service did not become healthy")
            time.sleep(.2)
        end = time.monotonic() + self.observe_seconds
        while time.monotonic() < end:
            if not self.healthy(slot, digest):
                raise RuntimeError("candidate service lost health during observation")
            time.sleep(.2)

    def restore(self, candidate, previous, has_previous):
        self.stop(candidate)
        if has_previous:
            self.start(previous)
            digest = hashlib.sha256((self.root / "slots" / previous / "payload").read_bytes()).hexdigest()
            self.observe(previous, digest)
