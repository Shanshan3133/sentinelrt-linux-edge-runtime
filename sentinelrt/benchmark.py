import hashlib
import json
import os
import platform
import math
import subprocess
from pathlib import Path
from .metrics import summarize, validate_result


def run_benchmark(binary, *, runs=5, warmup=1, tasks=10000, workers=2,
                  capacity=256, work_us=50, timeout=60, runner_id=None, observe_mode="none"):
    if runs < 3 or runs > 100 or warmup < 0 or warmup > 100 or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("runs must be 3..100, warmup 0..100, timeout > 0")
    if observe_mode not in {"none", "perf", "ebpf"}:
        raise ValueError("unknown observation mode")
    binary = str(Path(binary).resolve(strict=True))
    command = [binary, "--tasks", str(tasks), "--workers", str(workers),
               "--capacity", str(capacity), "--work-us", str(work_us)]
    results = []
    observations = []
    for iteration in range(warmup + runs):
        if observe_mode == "none":
            run = subprocess.run(command, capture_output=True, text=True, timeout=timeout, check=True)
            stdout, observation = run.stdout, None
        else:
            from .observe import observe_perf, observe_ebpf
            observation = (observe_perf if observe_mode == "perf" else observe_ebpf)(command, timeout=timeout)
            stdout = observation["stdout"]
        records = [json.loads(line) for line in stdout.splitlines() if line.strip()]
        if any(not isinstance(r, dict) for r in records):
            raise ValueError("runtime emitted a non-object record")
        final = [r for r in records if r.get("type") == "result"]
        if len(final) != 1:
            raise ValueError("expected exactly one result record")
        result = validate_result(final[0])
        if result["tasks"] != tasks:
            raise ValueError("incomplete benchmark workload")
        if iteration >= warmup:
            results.append(result)
            if observation:
                observations.append(observation)
    cpu_model = platform.processor()
    if Path("/proc/cpuinfo").exists():
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name") or line.startswith("Hardware"):
                cpu_model = line.partition(":")[2].strip()
                break
    machine = {"runner_id": runner_id or platform.node(), "system": platform.system(),
               "kernel": platform.release(), "arch": platform.machine(),
               "cpu": cpu_model, "cpu_count": os.cpu_count(),
               "affinity": sorted(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else None}
    report = summarize(results, {"tasks": tasks, "workers": workers, "capacity": capacity,
                                "work_us": work_us, "warmup": warmup, "observation": observe_mode}, machine)
    sources = {result.get("rss_source", "rusage_legacy") for result in results}
    if len(sources) != 1:
        raise ValueError("mixed RSS measurement sources")
    report["workload"]["rss_source"] = sources.pop()
    report["binary_sha256"] = hashlib.sha256(Path(binary).read_bytes()).hexdigest()
    if observations:
        report["observations"] = observations
    return report
