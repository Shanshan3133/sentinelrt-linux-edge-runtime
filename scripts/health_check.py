"""Run the staged application and check real completed workload metrics."""
import json
import os
import subprocess

run = subprocess.run([os.environ["SENTINEL_CANDIDATE"], "--tasks", "1000", "--work-us", "10"],
                     check=True, capture_output=True, text=True, timeout=5)
results = [json.loads(line) for line in run.stdout.splitlines()]
final = [row for row in results if row.get("type") == "result"]
if len(final) != 1 or final[0].get("tasks") != 1000 or final[0].get("p99_us", 0) <= 0:
    raise SystemExit("candidate did not complete the health workload")
