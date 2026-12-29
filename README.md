# SentinelRT — Linux Edge Runtime & Performance Regression Platform

[![CI](https://github.com/Shanshan3133/sentinelrt-linux-edge-runtime/actions/workflows/ci.yml/badge.svg)](https://github.com/Shanshan3133/sentinelrt-linux-edge-runtime/actions/workflows/ci.yml)
**v0.2.0** · C++20 · Python · Linux · [Shanshan3133](https://github.com/Shanshan3133) · [MIT](LICENSE)

SentinelRT runs repeatable workloads on Linux to test how edge applications handle queue pressure, process failures and interrupted updates. It measures latency from submission to completion, including time spent waiting for queue capacity.

[Architecture](docs/architecture.md) · [Performance case study](docs/performance-case.md) · [Validation logs](docs/validation.md) · [Deployment guide](docs/deployment.md)

## What the tests caught

- **A lock doubled tail latency.** In a controlled regression drill, two workers shared one lock during execution. Functional tests passed, but P99 rose 111% and throughput fell 52.5%. The [performance check failed](https://github.com/Shanshan3133/sentinelrt-linux-edge-runtime/actions/runs/50829239310) and [passed after the revert](https://github.com/Shanshan3133/sentinelrt-linux-edge-runtime/actions/runs/50829399995).
- **The launcher distorted memory readings.** After a launcher allocated 64 MiB and called `exec`, the process peak was 73,348 KiB. The new executable's `VmHWM` was 2,172 KiB. SentinelRT now [records both values](evidence/rss-launcher-check.json) and rejects comparisons across measurement methods.
- **An update lost power during a trial.** After QEMU stopped abruptly with [v2 pending in slot A](evidence/power-before.json), systemd [restored v1 in slot B](evidence/power-after.json) on reboot.

## Design

| Component | Implementation | Evidence |
| --- | --- | --- |
| [C++ runtime](src/runtime.cpp) | A [bounded queue](include/sentinel/queue.hpp) blocks producers at capacity and drains accepted tasks on shutdown. | [Concurrency tests](tests/queue_test.cpp) |
| [Process supervisor](sentinelrt/supervisor.py) | Applies cgroups v2 limits before execution and bounds retries with heartbeat and runtime deadlines. | [OOM and CPU throttling tests](integration/test_privileged.py) |
| [Performance checks](sentinelrt/metrics.py) | Validate workload and host metadata before comparing medians. Optional perf and [eBPF probes](observability/scheduler.bt) capture kernel activity. | [Benchmark report](docs/benchmark-report.md) |
| [Signed A/B updates](sentinelrt/update.py) | Verify Ed25519 signatures, persist trial state and commit only after health checks pass. | [Service recovery tests](integration/test_systemd.py) |
| [SocketCAN](sentinelrt/can.py) | Match replies by session and sequence number. | [Virtual CAN results](evidence/debian-can-rtt.json) · [ECU protocol](firmware/README.md) |

## Measurements

On Debian 12 under QEMU TCG (4 vCPUs, 4 GiB RAM), each run used 10,000 tasks, two workers, a queue capacity of 256 and 50 µs of busy work per task. The table shows [five-run medians](evidence/debian-benchmark.json) after one warm-up.

| Throughput | End-to-end P99 | CPU time | Peak RSS |
| ---: | ---: | ---: | ---: |
| 21,435 tasks/s | 13.32 ms | 1.104 s | 2,176 KiB |

On a hosted ARM64 runner, selecting two exact ranks reduced median percentile computation time for one million samples from 51.92 ms to 7.69 ms. In the full workload, CPU time fell 1.63%, P99 rose 8.11% and throughput fell 7.69%. [See the methods and raw data](docs/performance-case.md).

These synthetic workloads cover virtualized Linux and hosted ARM64. Physical CAN, STM32 integration, flash durability and hard real-time deadlines still require target hardware.

## Build and run

Use Ubuntu 24.04 or a comparable Linux distribution with C++20, CMake 3.20+ and Python 3.10+. Run commands from the repository root.

```bash
sudo apt-get update
sudo apt-get install -y build-essential cmake python3 libgtest-dev openssl
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build -j2
ctest --test-dir build --output-on-failure --timeout 30
python3 -m unittest discover -s tests -v
python3 -m unittest discover -s integration -v
build/sentinel-runtime --tasks 10000 --workers 2 --capacity 256 --work-us 50
```

CMake prefers system GoogleTest and otherwise downloads v1.15.2. For an offline build, install GoogleTest locally or use `-DBUILD_TESTING=OFF`. The Python modules run directly from the checkout. To install the CLI, run `python3 -m pip install .` in a virtual environment.

The Docker build runs C++ and Python unit tests. The container runs as a non-root user.

```bash
docker build -t sentinelrt:dev .
docker run --rm --memory=256m --cpus=1 --pids-limit=128 sentinelrt:dev
```

The container has no extra permissions for eBPF, perf or host cgroup management. Follow the [experiment guide](docs/experiments.md) on a dedicated Linux host or VM for privileged tests.

## Compare two builds

```bash
python3 -m sentinelrt.cli bench --binary build/sentinel-runtime \
  --runs 5 --warmup 1 --output results/baseline.json
# Rebuild the candidate on the same host before continuing.
python3 -m sentinelrt.cli bench --binary build/sentinel-runtime \
  --runs 5 --warmup 1 --output results/candidate.json
python3 -m sentinelrt.cli compare results/baseline.json results/candidate.json \
  --thresholds config/thresholds.json --output results/comparison.json
```

The CLI saves individual runs and compares medians. Default limits allow CPU time to rise 10%, peak RSS and P99 to rise 15% each, and throughput to fall 10%. Missing, negative or non-finite measurements, insufficient runs and incompatible workload or machine metadata invalidate a comparison.

Peak RSS comes from `VmHWM` in `/proc/self/status`. The diagnostic `process_maxrss_kib` can include launcher memory. Rebuild the baseline if `rss_source` changes.

Exit code 0 means success, 1 indicates a regression or exhausted supervisor retries, and 2 signals invalid input or an operational error. Shared CI runners introduce noise. Confirm release decisions on controlled hardware.

## Inject failures and recover

```bash
python3 -m sentinelrt.cli supervise --restarts 2 --heartbeat-timeout 2 \
  --run-timeout 60 --output results/supervisor.json -- build/sentinel-runtime
ulimit -c 0
python3 -m sentinelrt.cli supervise --restarts 2 --heartbeat-timeout 1 -- \
  build/sentinel-runtime --fault hang --fault-after 100
```

`crash` sends SIGABRT. `hang` stops the whole process with SIGSTOP. The supervisor reads heartbeats through a pipe, terminates the process group on timeout and retries. The hang persists across restarts, so the second example exits with code 1.

Pass `--cgroup-parent` with a delegated cgroups v2 subtree to apply resource limits before execution. Without it, the supervisor only manages the process lifecycle.

## Networking and kernel tracing

```bash
build/sentinel-net tcp 9000
build/sentinel-net can vcan0
bash observability/perf.sh build/sentinel-runtime --tasks 100000
sudo bpftrace observability/scheduler.bt PID
```

The TCP example echoes up to 4,096 bytes on loopback. The independent CAN receiver listens for standard data frames with ID `0x123`. Replace `PID` with the target process ID for manual tracing.

The eBPF probe measures the delay from scheduler wakeup to execution in microseconds. The CLI attaches before worker creation and saves observations as JSON.

```bash
sudo python3 -m sentinelrt.cli observe --mode ebpf --output results/ebpf.json \
  -- build/sentinel-runtime --tasks 10000
sudo python3 -m sentinelrt.cli bench --binary build/sentinel-runtime \
  --observe-mode perf --runs 5 --output results/observed-benchmark.json
python3 -m sentinelrt.cli can-rtt --interface vcan0 --count 1000 \
  --output results/can-rtt.json
```

For CAN timing, start `can-echo` in another process or integrate the [C protocol module](firmware/) with an STM32 board. See the [setup sequence](docs/experiments.md). Benchmark reports must use the same observation mode.

## Signed application updates

Local and HTTPS updates replace application files in two slots. The updater leaves the root filesystem image, MCU firmware and bootloader untouched. Use these keys for development only. Keep production signing keys offline.

```bash
mkdir -p results
openssl genpkey -algorithm ED25519 -out results/dev-private.pem
openssl pkey -in results/dev-private.pem -pubout -out results/dev-public.pem
python3 scripts/make_manifest.py build/sentinel-runtime --version 1 \
  --output results/manifest.json
openssl pkeyutl -sign -inkey results/dev-private.pem -rawin \
  -in results/manifest.json -out results/manifest.sig
python3 -m sentinelrt.cli update --root device --artifact build/sentinel-runtime \
  --manifest results/manifest.json --signature results/manifest.sig \
  --public-key results/dev-public.pem --timeout 10 -- python3 scripts/health_check.py
python3 scripts/run_active.py device --tasks 10000
python3 -m sentinelrt.cli recover --root device
```

The first successful installation establishes a fallback. Each later version must increase. The signature covers the version, payload digest and size. The updater stages the inactive slot, persists a pending record and runs a health check before committing the switch atomically. A failure or timeout preserves the previous slot. Recovery clears an interrupted trial.

Use `--service-unit sentinelrt-slot` for automatic systemd switching, health observation and rollback. Otherwise, stop and start the application manually. Restrict write access to the state directory, public key and health check program. See the [deployment guide](docs/deployment.md) for HTTPS installation and boot recovery.

## Experiments

[Robotics scheduling and Gazebo lab](robotics/README.md)
