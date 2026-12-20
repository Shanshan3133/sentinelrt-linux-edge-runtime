# Architecture and contracts

```mermaid
flowchart LR
    Producer[C++ task producer] --> Queue[Bounded blocking queue]
    Queue --> Workers[C++ worker threads]
    Workers --> Metrics[JSONL heartbeat and result]
    Metrics --> Supervisor[Python supervisor]
    Supervisor --> Cgroup[cgroups v2 child group]
    Metrics --> Bench[Repeated benchmark]
    Bench --> Compare[Strict regression gate]
    Kernel[Linux scheduler tracepoints] --> BPF[bpftrace histogram]
    Kernel --> Perf[perf counters]
    Manifest[Signed release manifest] --> Verify[OpenSSL verification]
    Verify --> Stage[Inactive application slot]
    Stage --> Health[Candidate health workload]
    Health --> Commit[Atomic durable state commit]
```

## Runtime

`sentinel-runtime` is a finite synthetic workload executor, designed to make
backpressure, scheduling and restart behavior measurable. It is not a robotics
real-time controller. One producer submits timestamped tasks to a bounded queue;
workers busy-spin for the requested service duration. `std::jthread` owns thread
lifetimes; close wakes producers and consumers and drains accepted tasks.
The queue mutex is the ownership boundary. Each accepted task has a unique
latency vector element, so workers never write the same memory location.

Latency is submit-before-enqueue to completion, **including producer backpressure**.
P50/P99 use nearest-rank over all accepted tasks, not a sampled histogram. At the
10 million task limit the latency vector alone consumes about 80 MB. There is no
open-loop arrival-rate model or coordinated-omission correction; results describe
this bounded producer workload only. CPU time is process user+system time, RSS is
Linux `/proc/self/status` VmHWM KiB for the current executable's memory map;
`getrusage.ru_maxrss` is retained separately for diagnosis because it survives exec
and can include a launcher's high-water mark. Kernel RSS accounting is approximate.
See the [getrusage manual](https://man7.org/linux/man-pages/man2/getrusage.2.html)
and [proc status fields](https://man7.org/linux/man-pages/man5/proc_pid_status.5.html).
Throughput is completed tasks / workload wall time.
The wall interval excludes waiting for the heartbeat thread to finish sleeping.
Heartbeats use stdout JSONL as anonymous-pipe IPC to the supervisor. Telemetry is
serialized. A standalone caller must continuously drain stdout.

SIGINT/SIGTERM stop accepting work, then drain the queue; a long task delays
shutdown. `--fault crash` raises SIGABRT. `--fault hang` raises SIGSTOP for the
entire process, including its independent heartbeat thread. These are explicit,
local test options, not remote control endpoints. Disable core dumps in fault
campaigns (`ulimit -c 0`). Heartbeat liveness alone does not prove task progress;
the separate run deadline bounds a live-but-stalled application.

## Isolation and recovery

The single-threaded Python supervisor starts a new process session. In cgroup
mode it writes its child PID to a newly created cgroup **before exec**, so no
application code or forked worker escapes the configured limits during startup.
The supervisor itself stays outside that cgroup. It requires an operator-provided
delegated parent with cpu, memory and pids already enabled; it does not alter the
system root hierarchy. Failed setup is fatal, never a silent unisolated fallback.
Memory swap is disabled; CPU quota uses a 100000-us period. CPUQuota=100000 is
one CPU worth of bandwidth, not affinity to a particular CPU.

Unexpected exit, missing heartbeats, invalid JSON and total deadline exhaustion
consume the restart budget. Full process groups are SIGKILLed and the leader
reaped before retry. Optional `cgroup.kill` cleans descendants that create their
own sessions. Without cgroups, a daemon using `setsid` can escape process-group
cleanup: supervise trusted, foreground workloads only. A service manager owns
supervisor termination/restart; this is not an init/subreaper implementation.

The `supervise` protocol is generic: an exit-0 process must emit exactly one
`{"type":"result",...}` object. Benchmark result validation is stricter and
requires complete metric fields. Output lines are bounded to 1 MiB. Child stderr
is inherited for diagnosis. `--run-timeout` is a maximum job duration, not a
performance threshold.

## Performance reports

Each report preserves individual measured runs, medians, workload parameters,
machine/kernel/CPU/affinity metadata and a binary SHA-256 for provenance. Machine
and workload metadata must match. Binary digests intentionally differ when
comparing revisions. Four gates detect increasing CPU/RSS/P99 and decreasing
throughput; thresholds are relative fractions. Exit 0 means no detected regression,
1 means regression/job failure, 2 means invalid input/operational failure. Missing,
zero, NaN, infinity, partial results and inconsistent summaries fail closed.

Medians and relative thresholds are an initial heuristic, not a significance test.
Kernel changes deliberately invalidate comparisons. Governor, thermal state, host
contention, background load and container limits are not fully fingerprinted:
control and record them in an experiment log. Hosted CI cannot prove a 10% change.

## Application A/B transaction

`update` accepts one executable payload, a detached Ed25519 signature and a strict
JSON manifest `{schema, version, sha256, size}`. It invokes OpenSSL to authenticate
the exact staged manifest bytes, bounds payload size and hashes the bytes copied
to staging. The `ota` wrapper downloads fixed-name release files over verified
HTTPS before invoking the same transaction. Public key provisioning and release
signing are external; private signing keys never enter the updater.

Layout:

```text
device/
  update.lock          # OS file lock, automatically released after crashes
  state.json           # authoritative active slot, versions, highest commit, pending
  slots/A/payload
  slots/B/payload
  health/A.json        # workload health; only this subdirectory is service-writable
  health/B.json
```

1. Acquire exclusive updater lock; recover any pending trial to previous slot.
2. Verify signature, monotonic committed version, artifact size and SHA-256.
3. Replace inactive payload, fsync payload and containing directories.
4. Persist pending transaction; active still points to previous known good slot.
5. Run trusted health command with `SENTINEL_CANDIDATE` and `SENTINEL_VERSION`.
6. If healthy, atomically replace state to commit candidate and version high-water
   mark. On health failure/timeout, clear pending and keep previous active slot.

A crash before commit retains old state; a crash after durable commit selects the
new state. A pending trial recovered after restart always selects previous.
This relies on local filesystem rename/fsync behavior; it is not a guarantee for
arbitrary NFS, flash firmware or faulty storage. First installation has no
committed fallback; provision and validate a first release before deployment.

This is an **application-slot OTA implementation**. It does not flash rootfs or
configure a bootloader. With `--service-unit`, it switches systemd slot instances,
checks successful workload cycles and observes health before commit; failed trials
restore the previous service. Boot recovery resolves pending trials or starts the
committed slot. The agent keeps publishing health after commit; later failures use
systemd restart policy. See deployment.md for lifecycle details. In unmanaged mode,
stop the service first and launch the committed slot with scripts/run_active.py.
The directory, public key and health command must be writable only by the trusted
deployment user. Local state high-water mark is not hardware-backed anti-rollback
against a privileged attacker. Key rotation, revocation, signed hardware models,
attestation and power-cut testing remain production work.

## Transports and observability

`sentinel-net tcp PORT` is a loopback-only, single-request echo demo (max 4096
bytes, 1s idle read timeout). It demonstrates sockets and partial-send handling,
not an authenticated network protocol or a CAN gateway. `sentinel-net can IFACE`
subscribes to standard data frames with ID 0x123 and emits ID/length JSON. Payload
interpretation beyond this demo requires actual hardware requirements. The
`can-rtt`/`can-echo` commands and firmware module use a separate 0x120/0x121
session/sequence echo protocol. CAN FD is not enabled.

The bpftrace program records scheduler wakeup-to-running logarithmic histograms.
It tracks the initial PID plus subsequently forked threads/descendants. Attach
before worker creation. Tracepoint field support, tracing privileges and BTF vary
by kernel. This is a kernel metric distinct from the runtime end-to-end P99;
preemption-only runnable delay is not included. `observe` captures structured JSON.
`bench --observe-mode perf|ebpf` archives each measured observation with its
application metrics and records the mode in workload metadata so traced and
untraced measurements cannot be compared accidentally.
