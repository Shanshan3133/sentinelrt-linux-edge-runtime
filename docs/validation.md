# v0.2 Linux validation record

This record covers the original v0.2 acceptance run. The [later ARM64 experiments](performance-case.md) include a ninth CTest case for exact percentile selection.

## Environment

A standalone QEMU 11.2 TCG guest ran with four vCPUs and 4 GiB RAM on a Windows host. The QEMU and Debian downloads matched their published checksums.

- Alpine 3.22.8, Linux 6.12.115-virt and GCC 14.2 supported early portability checks.
- Debian 12, Linux 6.1.0-59-amd64, GCC 12.2 and Python 3.11 supported full acceptance with cgroups v2, vcan, tracefs, perf, bpftrace and systemd enabled.

## Results

| Check | Outcome |
| --- | --- |
| [Release C/C++ build and CTest](../evidence/debian-ctest.log) | 8/8 passed |
| [Python unit tests](../evidence/debian-unit.log) | 28/28 passed, no skips |
| [Linux integration tests](../evidence/debian-integration.log) | 19/19 passed, no skips |
| [AddressSanitizer and UBSan](../evidence/sanitize-test.log) | 8/8 passed |
| TLS and Ed25519 updates | Passed signature, integrity, candidate execution and rollback checks |
| systemd | Passed slot switching, failed health checks and recovery after updater SIGKILL |
| [Simulated power loss](../evidence/power-recovery.log) | Restored committed v1/B after interrupting pending v2/A |
| Docker | Local resource-limited run and hosted build passed |
| [Build workflow](https://github.com/Shanshan3133/sentinelrt-linux-edge-runtime/actions/runs/50696820773) | Both Linux sanitizer configurations, Windows and Docker passed |
| [Kernel workflow](https://github.com/Shanshan3133/sentinelrt-linux-edge-runtime/actions/runs/50696836949) | cgroups and vcan passed |
| [Paired performance workflow](https://github.com/Shanshan3133/sentinelrt-linux-edge-runtime/actions/runs/50697013831) | Same-revision pipeline check passed |

The three hosted workflows above tested `19847ca81517a0e1e9e2488e1ef21fcb8b7c3257`. The [original paired reports](../evidence/performance-ci/) used that revision for both builds to exercise collection, comparability and threshold checks. They establish neither a speedup nor statistical equivalence.

## Findings

**Startup coordination.** The first virtual CAN run exposed a race between the sender and the ECU. The sender now waits for a socket readiness signal. Python cold starts under emulation exceeded the transient recovery test's original 0.4-second budget. That test now uses the production two-second heartbeat timeout. The fast hang test retains a shorter deadline. The eBPF cleanup path also handles missing map entries.

**Interrupted update.** After `deploy/install.sh` installed the services, the unprivileged `sentinelrt` account ran the slot service. QEMU was terminated during the [v2/A observation window](../evidence/power-before.json). On reboot from the same disk, systemd selected [v1/B](../evidence/power-after.json), cleared the pending record and verified service health.

**Memory accounting.** A launcher allocated 64 MiB before executing the runtime. The [launcher experiment](../evidence/rss-launcher-check.json) measured a process peak of 73,348 KiB and an executable VmHWM of 2,172 KiB. The runtime uses the latter and retains the former for diagnostics. The change corrects the measurement method. Actual allocations did not shrink as a result, and kernel RSS estimates remain approximate.

## Coverage and remaining work

- Queue wakeup, draining, exactly-once processing and the ECU protocol.
- Metric validation, threshold boundaries, known regressions, CLI exit codes and workload or host mismatches.
- Crash and hang recovery, bounded retries, total deadlines, SIGTERM draining and agent health.
- Cgroup membership, limits, OOM kills, CPU throttling and cleanup.
- TCP echo, SocketCAN reception, session and sequence matching, perf counters and scheduler histograms.
- TLS trust, signature verification, increasing versions, ELF execution, failed trials and restart recovery.

Follow the [build instructions](../README.md), [experiment guide](experiments.md) and [deployment guide](deployment.md). Run `bash scripts/acceptance.sh` to save logs and JSON, then check for skipped tests. See the [benchmark report](benchmark-report.md) for measurements.

The guest exercised Linux kernel features under emulation. Physical CAN, board integration, flash and power-loss testing, sustained load and robot safety validation remain open. Updates cover application slots only.
