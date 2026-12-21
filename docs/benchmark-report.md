# Linux benchmark results under QEMU

These measurements validate data collection and regression checks in a QEMU TCG guest. They do not predict performance on an STM32, robot or physical edge board.

The Release build ran on Debian 12, Linux `6.1.0-59-amd64`, GCC 12.2, x86-64, four virtual CPUs and 4 GiB RAM. The current report uses `proc_vmhwm`. Earlier `getrusage` peaks may include the launcher, so comparing those values directly would misrepresent memory usage.

## Runtime

The [raw benchmark](../evidence/debian-benchmark.json) covers 10,000 tasks per run, two workers, queue capacity 256 and 50 µs of busy work per task. After one warm-up, five runs used no perf or eBPF instrumentation.

| Metric | Median |
| --- | ---: |
| Process CPU time | 1.10405 s |
| Executable VmHWM | 2,176 KiB |
| End-to-end P99 | 13,318.7 µs |
| Throughput | 21,435.4 tasks/s |

P99 includes producer blocking and queue residence time. Individual P99 values ranged from 13,126.5 to 14,608.7 µs. VmHWM ranged from 2,172 to 4,004 KiB. Kernel RSS estimates can vary substantially for short, low-memory jobs. Establish release baselines with representative workloads on controlled target hardware.

## Virtual CAN

A Python ECU on `vcan0` echoed request ID `0x120` on reply ID `0x121`. Each eight-byte payload carried a session and sequence number.

| Metric | [Observed result](../evidence/debian-can-rtt.json) |
| --- | ---: |
| Sent / received | 100 / 100 |
| Lost in this run | 0 |
| RTT P50 | 481.48 µs |
| RTT P99 | 1,077.75 µs |

The test covers framing, filtering, sequence matching and timing. It excludes physical arbitration, bitrate, transceivers, wiring and STM32 interrupt or RTOS behavior. A short run cannot establish sustained loss rates.

## Kernel observations and fault tests

- The [perf report](../evidence/debian-observed.json) records task clock, context switches, migrations and page faults per run.
- The [eBPF trace](../evidence/debian-ebpf.json) captured a wakeup-to-running histogram in microseconds without helper errors.
- A 256 MiB allocation under a 32 MiB cgroup limit triggered a kernel OOM kill, confirmed by `oom_kill`.
- A busy loop at 10% CPU bandwidth produced a positive `nr_throttled` count in `cpu.stat`.
- Integration tests covered TCP, crashes, hangs, transient recovery, signed OTA over TLS and systemd service transitions.

See the [validation record](validation.md) for test counts, sanitizer coverage and recovery after simulated power loss.
