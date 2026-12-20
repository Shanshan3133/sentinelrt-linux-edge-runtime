"""Heartbeat supervision with process-group teardown and optional cgroup v2 limits."""
import json
import math
import os
import selectors
import signal
import subprocess
import sys
import time
from pathlib import Path


class Cgroup:
    def __init__(self, parent, name, *, memory_bytes=268435456, cpu_quota=100000, pids=128):
        parent = Path(parent).resolve(strict=True)
        if not name or not all(c.isalnum() or c in "-_" for c in name):
            raise ValueError("invalid cgroup name")
        if min(memory_bytes, cpu_quota, pids) <= 0:
            raise ValueError("cgroup limits must be positive")
        if not (parent / "cgroup.controllers").exists():
            raise ValueError("not a cgroup v2 parent")
        enabled = set((parent / "cgroup.subtree_control").read_text().split())
        if not {"cpu", "memory", "pids"}.issubset(enabled):
            raise ValueError("delegate and enable cpu memory pids on parent before starting")
        self.path = parent / name
        self.path.mkdir()  # Never reuse an existing group belonging to another process.
        try:
            self._write("memory.max", str(memory_bytes))
            self._write("memory.swap.max", "0")
            self._write("cpu.max", f"{cpu_quota} 100000")
            self._write("pids.max", str(pids))
        except BaseException:
            self.path.rmdir()
            raise

    def _write(self, name, value):
        (self.path / name).write_text(value)

    def attach(self):
        # Called before exec; supervisor is single threaded. Forked children inherit membership.
        self._write("cgroup.procs", str(os.getpid()))

    def close(self):
        # cgroup.kill also catches descendants that started a new process session.
        kill = self.path / "cgroup.kill"
        if kill.exists():
            kill.write_text("1")
        deadline = time.monotonic() + 2
        while "populated 1" in (self.path / "cgroup.events").read_text():
            if time.monotonic() >= deadline:
                raise RuntimeError(f"cgroup still populated: {self.path}")
            time.sleep(.02)
        self.path.rmdir()


def terminate(process):
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    process.wait(timeout=5)


def attempt(command, heartbeat_timeout, run_timeout, cgroup=None):
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=None,
                               start_new_session=True, preexec_fn=cgroup.attach if cgroup else None)
    start = last = time.monotonic()
    buffer = b""
    reason = None
    result = None
    selector = selectors.DefaultSelector()
    try:
        os.set_blocking(process.stdout.fileno(), False)
        selector.register(process.stdout, selectors.EVENT_READ)
        while True:
            now = time.monotonic()
            if now - start > run_timeout:
                reason = "run_timeout"; break
            if now - last > heartbeat_timeout:
                reason = "heartbeat_timeout"; break
            for key, _ in selector.select(timeout=.05):
                data = os.read(key.fd, 65536)
                if not data:
                    selector.unregister(key.fileobj)
                    continue
                buffer += data
                if len(buffer) > 1048576:
                    reason = "oversized_output"; break
                while b"\n" in buffer:
                    line, buffer = buffer.split(b"\n", 1)
                    try:
                        record = json.loads(line)
                    except (ValueError, UnicodeError):
                        reason = "invalid_output"; break
                    if not isinstance(record, dict):
                        reason = "invalid_output"; break
                    if record.get("type") == "heartbeat":
                        last = time.monotonic()
                    elif record.get("type") == "result":
                        if result is not None:
                            reason = "duplicate_result"; break
                        result = record
                if reason:
                    break
            if reason:
                break
            code = process.poll()
            if code is not None and not selector.get_map():
                reason = "success" if code == 0 and result is not None and not buffer else "process_failure"
                break
        return {"reason": reason, "returncode": process.poll(), "result": result,
                "elapsed_s": time.monotonic() - start}
    finally:
        terminate(process)  # Also kills surviving children after the leader exits.
        selector.close()
        process.stdout.close()


def supervise(command, *, heartbeat_timeout=2, run_timeout=60, restarts=2,
              cgroup_parent=None, memory_bytes=268435456, cpu_quota=100000, pids=128):
    if sys.platform != "linux":
        raise RuntimeError("process supervision requires Linux")
    if not command or restarts < 0 or restarts > 100:
        raise ValueError("nonempty command and 0..100 restarts required")
    if not all(math.isfinite(t) and t > 0 for t in (heartbeat_timeout, run_timeout)):
        raise ValueError("timeouts must be finite and positive")
    history = []
    for index in range(restarts + 1):
        group = Cgroup(cgroup_parent, f"sentinel-{os.getpid()}-{index}",
                       memory_bytes=memory_bytes, cpu_quota=cpu_quota, pids=pids) if cgroup_parent else None
        try:
            record = attempt(command, heartbeat_timeout, run_timeout, group)
        finally:
            if group:
                group.close()
        record["attempt"] = index + 1
        history.append(record)
        if record["reason"] == "success":
            return {"success": True, "attempts": history}
        if index < restarts:
            time.sleep(min(.1 * 2 ** index, 2))
    return {"success": False, "attempts": history}
