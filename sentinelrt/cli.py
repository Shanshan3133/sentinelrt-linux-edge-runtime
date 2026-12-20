import argparse
import json
import subprocess
import sys
from pathlib import Path
from .benchmark import run_benchmark
from .metrics import compare
from .supervisor import supervise
from .update import apply_update, atomic_json, recover
from .ota import ota_update
from .service import SystemdSlots
from .observe import observe_perf, observe_ebpf
from .can import round_trip, echo


def emit(value, output=None):
    if output:
        atomic_json(Path(output), value)
    print(json.dumps(value, indent=2, allow_nan=False))


def main(argv=None):
    parser = argparse.ArgumentParser(prog="sentinelrt")
    sub = parser.add_subparsers(dest="action", required=True)
    bench = sub.add_parser("bench")
    bench.add_argument("--binary", required=True)
    bench.add_argument("--output", required=True)
    for option, default in (("runs", 5), ("warmup", 1), ("tasks", 10000), ("workers", 2),
                            ("capacity", 256), ("work-us", 50)):
        bench.add_argument("--" + option, type=int, default=default)
    bench.add_argument("--timeout", type=float, default=60)
    bench.add_argument("--runner-id")
    bench.add_argument("--observe-mode", choices=["none", "perf", "ebpf"], default="none")
    diff = sub.add_parser("compare")
    diff.add_argument("baseline"); diff.add_argument("candidate")
    diff.add_argument("--thresholds")
    diff.add_argument("--output")
    watch = sub.add_parser("supervise")
    watch.add_argument("--heartbeat-timeout", type=float, default=2)
    watch.add_argument("--run-timeout", type=float, default=60)
    watch.add_argument("--restarts", type=int, default=2)
    watch.add_argument("--cgroup-parent")
    watch.add_argument("--memory-bytes", type=int, default=268435456)
    watch.add_argument("--cpu-quota", type=int, default=100000)
    watch.add_argument("--pids", type=int, default=128)
    watch.add_argument("--output")
    watch.add_argument("command", nargs=argparse.REMAINDER)
    update = sub.add_parser("update")
    for option in ("root", "artifact", "manifest", "signature", "public-key"):
        update.add_argument("--" + option, required=True)
    update.add_argument("--timeout", type=float, default=10)
    update.add_argument("--service-unit")
    update.add_argument("health_command", nargs=argparse.REMAINDER)
    recovery = sub.add_parser("recover")
    recovery.add_argument("--root", required=True)
    recovery.add_argument("--service-unit")
    ota = sub.add_parser("ota")
    for option in ("root", "release-url", "public-key"):
        ota.add_argument("--" + option, required=True)
    ota.add_argument("--timeout", type=float, default=30)
    ota.add_argument("--health-timeout", type=float, default=10)
    ota.add_argument("--allow-local-http", action="store_true")
    ota.add_argument("--ca-file")
    ota.add_argument("--service-unit")
    ota.add_argument("health_command", nargs=argparse.REMAINDER)
    observe = sub.add_parser("observe")
    observe.add_argument("--mode", choices=["perf", "ebpf"], required=True)
    observe.add_argument("--timeout", type=float, default=60)
    observe.add_argument("--output", required=True)
    observe.add_argument("command", nargs=argparse.REMAINDER)
    can_rtt = sub.add_parser("can-rtt")
    can_rtt.add_argument("--interface", required=True)
    can_rtt.add_argument("--count", type=int, default=100)
    can_rtt.add_argument("--timeout", type=float, default=.1)
    can_rtt.add_argument("--output", required=True)
    can_echo = sub.add_parser("can-echo")
    can_echo.add_argument("--interface", required=True)
    args = vars(parser.parse_args(argv))
    action = args.pop("action")
    output = args.pop("output", None)
    try:
        unit = args.pop("service_unit", None)
        if unit:
            args["service"] = SystemdSlots(args["root"], unit)
        if action == "bench":
            result = run_benchmark(**args)
        elif action == "compare":
            thresholds = json.loads(Path(args["thresholds"]).read_text()) if args["thresholds"] else {
                "cpu_s": .10, "rss_kib": .15, "p99_us": .15, "throughput_tps": .10}
            result = compare(json.loads(Path(args["baseline"]).read_text()),
                             json.loads(Path(args["candidate"]).read_text()), thresholds)
        elif action == "supervise":
            if args["command"][:1] == ["--"]:
                args["command"] = args["command"][1:]
            result = supervise(**args)
        elif action == "update":
            if args["health_command"][:1] == ["--"]:
                args["health_command"] = args["health_command"][1:]
            result = apply_update(**args)
        elif action == "ota":
            if args["health_command"][:1] == ["--"]:
                args["health_command"] = args["health_command"][1:]
            result = ota_update(**args)
        elif action == "observe":
            mode = args.pop("mode")
            if args["command"][:1] == ["--"]:
                args["command"] = args["command"][1:]
            if not args["command"]:
                raise ValueError("observation command required")
            result = (observe_perf if mode == "perf" else observe_ebpf)(**args)
        elif action == "can-rtt":
            result = round_trip(**args)
            emit(result, output)
            return 1 if result["lost"] else 0
        elif action == "can-echo":
            echo(**args)
            return 0
        else:
            result = recover(**args)
        emit(result, output)
        return 1 if result.get("regression") or result.get("success") is False else 0
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        print(f"sentinelrt: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
