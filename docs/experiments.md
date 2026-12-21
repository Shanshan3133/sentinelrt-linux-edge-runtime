# Linux / hardware validation runbook

No measurements in this repository are represented as hardware results. Save
real report JSON, kernel configuration, command line, commit IDs, compiler
version, board model, governor, temperature, power supply and CAN bit timing
alongside each campaign. Never commit private release keys.

## Reproducible performance campaign

Use a dedicated Linux device (x86_64 or ARM64). Build Release, pin both baseline
and candidate to the same allowed CPU set, use identical limits, let temperature
stabilize, and alternate A/B execution order across campaigns. Example, after
building two revisions in separate worktrees:

```bash
mkdir -p results
taskset -c 2,3 python3 -m sentinelrt.cli bench --binary ../baseline/build/sentinel-runtime \
  --runs 9 --warmup 2 --tasks 100000 --workers 2 --work-us 50 \
  --runner-id edge-board-01 --output results/baseline.json
taskset -c 2,3 python3 -m sentinelrt.cli bench --binary build/sentinel-runtime \
  --runs 9 --warmup 2 --tasks 100000 --workers 2 --work-us 50 \
  --runner-id edge-board-01 --output results/candidate.json
python3 -m sentinelrt.cli compare results/baseline.json results/candidate.json \
  --thresholds config/thresholds.json --output results/comparison.json
```

Use CPUs actually present and allowed on the device. A candidate with increased
service work (`--work-us`) changes the workload and is deliberately incomparable;
to validate detection, introduce an implementation overhead while keeping CLI
parameters fixed. Unit tests separately verify known synthetic degradations.
Review raw runs for variability and rerun campaigns in reversed order before
attributing a change to a commit. No statistically justified false-positive rate
is claimed by the median gate.

## Delegated cgroups v2

Recommended: have systemd create a transient delegated scope and run the
supervisor as the intended unprivileged user inside that scope. On a disposable
Linux VM, the following root-only setup is an alternative for integration tests.
It changes root subtree controller configuration, so inspect the hierarchy first;
do not use on a shared production host.

```bash
test -f /sys/fs/cgroup/cgroup.controllers
cat /sys/fs/cgroup/cgroup.controllers
sudo sh -c 'echo "+cpu +memory +pids" > /sys/fs/cgroup/cgroup.subtree_control'
sudo mkdir /sys/fs/cgroup/sentinelrt-lab
sudo sh -c 'echo "+cpu +memory +pids" > /sys/fs/cgroup/sentinelrt-lab/cgroup.subtree_control'
sudo env SENTINEL_CGROUP_PARENT=/sys/fs/cgroup/sentinelrt-lab \
  python3 -m unittest discover -s integration -p test_privileged.py -v
sudo python3 -m sentinelrt.cli supervise --cgroup-parent /sys/fs/cgroup/sentinelrt-lab \
  --memory-bytes 134217728 --cpu-quota 50000 --pids 32 -- build/sentinel-runtime
sudo rmdir /sys/fs/cgroup/sentinelrt-lab
```

On hosts where controllers are unavailable or managed differently, setup must
fail visibly. Never run privileged Python/code from an untrusted checkout. The
opt-in tests check control file values, child membership and cleanup; add real
OOM/throttling measurements on the target before claiming enforcement coverage.
See [kernel cgroup v2 documentation](https://www.kernel.org/doc/html/latest/admin-guide/cgroup-v2.html).

## Fault recovery

```bash
ulimit -c 0
python3 -m sentinelrt.cli supervise --restarts 2 --heartbeat-timeout 1 \
  --output results/crash.json -- build/sentinel-runtime \
  --tasks 10000 --fault crash --fault-after 100
python3 -m sentinelrt.cli supervise --restarts 2 --heartbeat-timeout 1 \
  --output results/hang.json -- build/sentinel-runtime \
  --tasks 10000 --fault hang --fault-after 100
```

Both intentionally return 1 after three failed attempts. Fault flags persist
across retries, so recovery means a clean teardown and bounded retry, not that a
permanently broken workload magically succeeds. Record attempt durations and
verify no remaining PIDs/cgroups. For a one-shot recovery campaign use a trusted
test workload that records its first failure durably and succeeds on restart.

## SocketCAN and STM32 integration

Virtual CAN requires no physical device:

```bash
sudo modprobe vcan
sudo ip link add dev vcan0 type vcan
sudo ip link set vcan0 up
SENTINEL_CAN_INTERFACE=vcan0 python3 -m unittest discover -s integration -p test_privileged.py -v
# Optional interactive demo in separate terminals:
build/sentinel-net can vcan0
cansend vcan0 123#53454E54494E454C
sudo ip link delete vcan0
```

For STM32: use a Linux-supported USB-CAN interface; connect CAN_H/CAN_L and
reference ground with correctly placed 120-ohm termination at both bus ends.
Set the same bitrate on both sides (example: 500 kbit/s, confirm firmware first):

```bash
sudo ip link set can0 type can bitrate 500000
sudo ip link set can0 up
ip -details -statistics link show can0
build/sentinel-net can can0
```

Configure ECU firmware to publish standard ID 0x123 with eight data bytes. Start
with sequence number + ECU uptime in an agreed endianness; use `candump` to
inspect actual payload bytes (the current runtime demo prints only ID/length).
Record frame count, CAN errors, drop rate, bus load and restart events for a
60-minute soak. Do not claim one-way latency without synchronized clocks; a
future request/echo ECU protocol can measure host-observed round-trip latency.
Actual STM32 firmware, CAN identifiers beyond this demo and wiring must be
adapted to the user's board. See [SocketCAN documentation](https://docs.kernel.org/networking/can.html).

## Kernel observation

```bash
bash observability/perf.sh build/sentinel-runtime --tasks 100000 --work-us 50
```

For bpftrace, launch stopped, attach, then continue after probe startup:

```bash
bash -c 'kill -STOP $$; exec build/sentinel-runtime --tasks 100000 --work-us 50' &
target=$!
echo "$target"   # In another terminal: sudo bpftrace observability/scheduler.bt PID
# Wait until bpftrace says probes are attached, then:
kill -CONT "$target"
wait "$target"
# Ctrl-C bpftrace to print the histogram.
```

The initial shell PID is preserved by exec; tracing thread creation beforehand
lets the script discover worker TIDs. Handle interrupted lab runs by terminating
the stopped job. Validate tracepoint formats and privileges on each kernel.

## Update and power-loss campaign

Run the README signing/update example. After provisioning v1, stage v2 with a
failing or timing-out health check and verify v1 remains active. Test modified
manifest, modified payload and lower version rejection. In a disposable VM,
interrupt the updater during the durable pending trial, run `recover`, and check
the previous slot. Unit tests model interrupted state; real power-cut tests,
storage failure injection and bootloader rollback are not completed here.

In the v0.2 recovery trial, QEMU was forcibly terminated while v2 in slot A was pending. On reboot from the same disk, the enabled systemd recovery service restored v1 in slot B. See the [pending state](../evidence/power-before.json), [recovered state](../evidence/power-after.json) and [boot log](../evidence/power-recovery.log). Physical power interruption, flash durability and bootloader recovery require separate hardware tests.
