"""Long-running slot service: supervise finite runtime cycles and publish health."""
import argparse
import hashlib
import os
from pathlib import Path
import signal
import time
from .supervisor import supervise
from .update import atomic_json


def stop(signum, frame):
    raise KeyboardInterrupt


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--slot", choices=["A", "B"], required=True)
    args = parser.parse_args()
    payload = args.root.resolve() / "slots" / args.slot / "payload"
    digest = hashlib.sha256(payload.read_bytes()).hexdigest()
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    cycles = 0
    try:
        while True:
            result = supervise([str(payload), "--tasks", "1000", "--work-us", "10"],
                               heartbeat_timeout=2, run_timeout=5, restarts=0)
            cycles += 1
            atomic_json(args.root / "health" / f"{args.slot}.json", {
                "schema": 1, "slot": args.slot, "agent_pid": os.getpid(),
                "payload_sha256": digest, "timestamp": time.time(), "cycles": cycles,
                "success": result["success"], "last_attempt": result["attempts"][-1]})
            if not result["success"]:
                return 1
            time.sleep(.1)
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
