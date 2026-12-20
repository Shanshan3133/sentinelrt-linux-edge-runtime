"""Signed local application A/B deployment, not a bootloader/rootfs updater.

Trust boundary: state directory, public key, health executable, and invoking user
must be trusted. Public-key verification uses OpenSSL's established Ed25519 API.
"""
import contextlib
import hashlib
import json
import math
import os
import re
import signal
import shutil
import subprocess
import tempfile
import time
from pathlib import Path


def fsync_directory(path):
    if os.name == "posix":
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def atomic_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".state-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(value, stream, sort_keys=True, allow_nan=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
        fsync_directory(path.parent)
    finally:
        if os.path.exists(name):
            os.unlink(name)


@contextlib.contextmanager
def locked(root):
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    # flock auto releases on crash. Windows is supported only for state unit tests.
    with (root / "update.lock").open("a+b") as stream:
        if os.name == "posix":
            import fcntl
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        else:
            import msvcrt
            stream.seek(0); stream.write(b"0"); stream.flush(); stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        try:
            yield root
        finally:
            if os.name == "posix":
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
            else:
                stream.seek(0); msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)


def initial_state():
    return {"schema": 1, "active": "A", "versions": {"A": 0, "B": 0},
            "max_version": 0, "pending": None}


def read_state(root):
    path = root / "state.json"
    state = json.loads(path.read_text()) if path.exists() else initial_state()
    if not isinstance(state, dict) or type(state.get("schema")) is not int or state.get("schema") != 1 or state.get("active") not in ("A", "B"):
        raise ValueError("invalid update state")
    if not isinstance(state.get("versions"), dict) or set(state["versions"]) != {"A", "B"}:
        raise ValueError("invalid slot state")
    if any(type(v) is not int or v < 0 for v in [state.get("max_version"), *state["versions"].values()]):
        raise ValueError("invalid version state")
    if state["max_version"] < max(state["versions"].values()):
        raise ValueError("version high-water mark is inconsistent")
    pending = state.get("pending")
    if pending is not None:
        if not isinstance(pending, dict) or pending.get("previous") not in ("A", "B") or pending.get("candidate") not in ("A", "B"):
            raise ValueError("invalid pending transaction")
        if pending["previous"] == pending["candidate"]:
            raise ValueError("invalid pending slots")
    return state


def recover_state(root, state, service=None):
    if state["pending"]:
        if state["pending"].get("managed") and service is None:
            raise ValueError("pending managed update requires --service-unit for recovery")
        if service:
            service.restore(state["pending"]["candidate"], state["pending"]["previous"],
                            state["versions"][state["pending"]["previous"]] > 0)
        state["active"] = state["pending"]["previous"]
        state["pending"] = None
        atomic_json(root / "state.json", state)
    return state


def recover(root, service=None):
    with locked(root) as directory:
        state = recover_state(directory, read_state(directory), service)
        if service and state["versions"][state["active"]] > 0:
            service.start(state["active"])
            digest = hashlib.sha256((directory / "slots" / state["active"] / "payload").read_bytes()).hexdigest()
            service.observe(state["active"], digest)
        return state


def verify_signature(manifest_path, signature, public_key):
    subprocess.run(["openssl", "pkeyutl", "-verify", "-pubin", "-inkey", str(public_key),
                    "-rawin", "-in", str(manifest_path), "-sigfile", str(signature)],
                   check=True, capture_output=True, timeout=10)


def parse_manifest(data):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate manifest field")
            result[key] = value
        return result
    manifest = json.loads(data, object_pairs_hook=unique)
    if not isinstance(manifest, dict) or set(manifest) != {"schema", "version", "sha256", "size"}:
        raise ValueError("manifest must have schema, version, sha256, size")
    if type(manifest["schema"]) is not int or manifest["schema"] != 1 or type(manifest["version"]) is not int or manifest["version"] <= 0:
        raise ValueError("invalid manifest version")
    if type(manifest["size"]) is not int or not 0 < manifest["size"] <= 256 * 1024 * 1024:
        raise ValueError("artifact must be 1 byte..256 MiB")
    if not isinstance(manifest["sha256"], str) or not re.fullmatch(r"[0-9a-f]{64}", manifest["sha256"]):
        raise ValueError("invalid sha256")
    return manifest


def run_health(command, env, timeout):
    process = subprocess.Popen(command, env=env, start_new_session=os.name == "posix",
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        code = process.wait(timeout=timeout)
        if code:
            raise subprocess.CalledProcessError(code, command)
    finally:
        if os.name == "posix":
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        elif process.poll() is None:
            process.kill()
        process.wait(timeout=5)


def apply_update(root, artifact, manifest, signature, public_key, health_command, *, timeout=10, service=None):
    if not health_command or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("health command and positive timeout required")
    with locked(root) as directory:
        state = recover_state(directory, read_state(directory), service)
        # Verify an immutable local copy, then parse the exact verified bytes.
        with tempfile.TemporaryDirectory(prefix=".staging-", dir=directory) as stage:
            stage = Path(stage)
            raw = Path(manifest).read_bytes()
            if len(raw) > 65536:
                raise ValueError("oversized manifest")
            (stage / "manifest.json").write_bytes(raw)
            shutil.copyfile(signature, stage / "manifest.sig")
            verify_signature(stage / "manifest.json", stage / "manifest.sig", public_key)
            metadata = parse_manifest(raw)
            if metadata["version"] <= state["max_version"]:
                raise ValueError("version must exceed highest committed version")
            digest = hashlib.sha256()
            size = 0
            with Path(artifact).open("rb") as source, (stage / "payload").open("wb") as target:
                while chunk := source.read(1024 * 1024):
                    size += len(chunk)
                    if size > metadata["size"]:
                        raise ValueError("artifact larger than signed size")
                    digest.update(chunk); target.write(chunk)
                target.flush(); os.fsync(target.fileno())
            if size != metadata["size"] or digest.hexdigest() != metadata["sha256"]:
                raise ValueError("artifact integrity mismatch")
            previous = state["active"]
            candidate = "B" if previous == "A" else "A"
            if service:
                service.stop(candidate)
            slot = directory / "slots" / candidate
            slot.mkdir(parents=True, exist_ok=True)
            os.chmod(stage / "payload", 0o755)
            with (stage / "payload").open("r+b") as executable:
                os.fsync(executable.fileno())
            os.replace(stage / "payload", slot / "payload")
            fsync_directory(slot)
            fsync_directory(slot.parent)
            fsync_directory(directory)
            # Active stays on the known good slot during the trial. Pending is durable
            # before running any candidate; crash recovery always selects previous.
            state["pending"] = {"previous": previous, "candidate": candidate}
            if service:
                state["pending"]["managed"] = True
            atomic_json(directory / "state.json", state)
            env = os.environ.copy()
            env["SENTINEL_CANDIDATE"] = str(slot / "payload")
            env["SENTINEL_VERSION"] = str(metadata["version"])
            try:
                run_health(health_command, env, timeout)
                if service:
                    if state["versions"][previous] > 0:
                        service.stop(previous)
                    service.start(candidate)
                    service.observe(candidate, metadata["sha256"])
            except BaseException:
                recover_state(directory, state, service)
                raise
            state["active"] = candidate
            state["versions"][candidate] = metadata["version"]
            state["max_version"] = metadata["version"]
            state["pending"] = None
            atomic_json(directory / "state.json", state)
            return state
