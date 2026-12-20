"""Run from repository root: python3 scripts/run_active.py device --tasks 10000.

Recovery and exec are serialized with updates. The lock descriptor is closed
automatically on exec. Long-lived services should still be stopped before
updates (see docs/architecture.md).
"""
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sentinelrt.update import locked, read_state, recover_state  # noqa: E402

if len(sys.argv) < 2:
    raise SystemExit("usage: python3 scripts/run_active.py ROOT [RUNTIME_ARGS...]")
root = Path(sys.argv[1]).resolve()
with locked(root):
    state = recover_state(root, read_state(root))
    payload = root / "slots" / state["active"] / "payload"
    if state["versions"][state["active"]] == 0 or not payload.is_file():
        raise SystemExit("no committed application; provision a signed first release")
    os.execv(str(payload), [str(payload), *sys.argv[2:]])
