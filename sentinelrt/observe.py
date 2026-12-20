"""Structured perf counters and eBPF scheduler traces, with explicit failures."""
import json
import math
import os
from pathlib import Path
import selectors
import signal
import subprocess
import sys
import tempfile
import time
from .supervisor import terminate


def observe_perf(command, *, timeout=60):
    if sys.platform != "linux" or not command or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("Linux, a command, and a finite positive timeout are required")
    with tempfile.TemporaryDirectory(prefix="sentinel-perf-") as directory:
        csv = Path(directory) / "perf.csv"
        process = subprocess.Popen(["perf", "stat", "--no-big-num", "-x", ";", "-o", str(csv),
                              "-e", "task-clock,context-switches,cpu-migrations,page-faults",
                              "--", *command], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                              start_new_session=True, env={**os.environ, "LC_ALL": "C"})
        try:
            stdout, stderr = process.communicate(timeout=timeout)
            if process.returncode:
                raise subprocess.CalledProcessError(process.returncode, command, stdout, stderr)
        finally:
            terminate(process)
        counters = []
        for line in csv.read_text().splitlines():
            if not line or line.startswith("#"):
                continue
            fields = line.split(";")
            if len(fields) >= 3:
                try:
                    value = float(fields[0].strip())
                except ValueError:
                    raise RuntimeError(f"perf counter unavailable: {line}") from None
                counters.append({"event": fields[2].strip(), "value": value, "unit": fields[1].strip()})
        if len(counters) != 4:
            raise RuntimeError("perf did not report all requested counters")
        return {"schema": 1, "source": "perf", "command": command,
                "counters": counters, "stdout": stdout, "stderr": stderr}


def observe_ebpf(command, *, timeout=60):
    if sys.platform != "linux" or not command or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("Linux, a command, and a finite positive timeout are required")
    source = Path(__file__).with_name("scheduler.bt").read_text()
    # Shell stops after exec handoff from Popen (preexec SIGSTOP would deadlock Popen).
    target = subprocess.Popen(["bash", "-c", 'kill -STOP $$; exec "$@"', "sentinel", *command],
                              start_new_session=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    tracer = None
    try:
        source = source.replace("$1", str(target.pid)).replace(
            'printf("Tracing target %d; Ctrl-C to print histograms\\n", ' + str(target.pid) + ');',
            'printf("SENTINEL_READY\\n");')
        tracer = subprocess.Popen(["bpftrace", "-q", "-f", "json", "-e", source],
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
        selector = selectors.DefaultSelector()
        prefix = b""
        try:
            selector.register(tracer.stdout, selectors.EVENT_READ)
            deadline = time.monotonic() + 30
            while b"SENTINEL_READY" not in prefix:
                if tracer.poll() is not None:
                    raise RuntimeError("bpftrace failed to attach: " + tracer.stderr.read().decode(errors="replace"))
                if time.monotonic() > deadline:
                    raise TimeoutError("bpftrace attach deadline exceeded")
                if selector.select(.1):
                    prefix += os.read(tracer.stdout.fileno(), 65536)
        finally:
            selector.close()
        os.kill(target.pid, signal.SIGCONT)
        stdout, stderr = target.communicate(timeout=timeout)
        if target.returncode:
            raise subprocess.CalledProcessError(target.returncode, command, stdout, stderr)
        tracer.send_signal(signal.SIGINT)
        rest, errors = tracer.communicate(timeout=10)
        if tracer.returncode not in (0, -signal.SIGINT):
            raise RuntimeError("bpftrace failed: " + errors.decode(errors="replace"))
        events = [json.loads(line) for line in (prefix + rest).decode().splitlines() if line.strip().startswith("{")]
        if any(event.get("type") == "helper_error" for event in events):
            raise RuntimeError("bpftrace reported a kernel helper error")
        return {"schema": 1, "source": "ebpf", "command": command, "events": events,
                "stdout": stdout.decode(), "stderr": stderr.decode(), "tracer_stderr": errors.decode()}
    finally:
        terminate(target)
        target.stdout.close(); target.stderr.close()
        if tracer:
            terminate(tracer)
            tracer.stdout.close(); tracer.stderr.close()
