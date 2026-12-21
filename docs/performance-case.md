# Performance regression drill and ARM64 optimization

## Why functional tests missed a scheduling regression

On an isolated branch, [50063a9](https://github.com/Shanshan3133/sentinelrt-linux-edge-runtime/commit/50063a9) made both workers hold the same mutex from the start of each task until completion was recorded. Every task still finished, but only one worker could execute at a time. [Functional CI passed](https://github.com/Shanshan3133/sentinelrt-linux-edge-runtime/actions/runs/50829237443) and [the performance check failed](https://github.com/Shanshan3133/sentinelrt-linux-edge-runtime/actions/runs/50829239310). Commit [e7a5a11](https://github.com/Shanshan3133/sentinelrt-linux-edge-runtime/commit/e7a5a11) reverted the change and [the next check passed](https://github.com/Shanshan3133/sentinelrt-linux-edge-runtime/actions/runs/50829399995). The injected fault never reached main.

Each manual workflow dispatch automatically builds both revisions, runs benchmarks, saves the report and returns the gate verdict. Each job measured baseline `2ad6100` first and the candidate second on the same x86-64 runner. The two jobs used separate instances. Each build ran two warm-ups and seven measured trials with 10,000 tasks, two workers, queue capacity 256 and 50 µs of work per task.

| Median | [Baseline → fault](../evidence/drill/blocked/comparison.json) | [Fresh baseline → fix](../evidence/drill/fixed/comparison.json) | Allowed degradation |
| --- | ---: | ---: | ---: |
| CPU time (s) | 0.560 → 0.629 | 0.569 → 0.568 | 10% |
| Peak RSS (KiB) | 4,116 → 4,112 | 4,040 → 4,044 | 15% |
| P99 (ms) | 7.014 → 14.797 | 7.163 → 7.177 | 15% |
| Throughput (tasks/s) | 37,415 → 17,776 | 37,012 → 36,992 | 10% |

## Computing exact percentiles on ARM64

The runtime reports just two ranks. Sorting all samples costs O(n log n). The [new implementation](../include/sentinel/percentiles.hpp) selects P99 first and then locates P50 in the lower partition, taking linear time on average. [Tests](../tests/queue_test.cpp) check empty input and compare against a full sort for sizes 1 through 1,024.

The [native ARM64 workflow](https://github.com/Shanshan3133/sentinelrt-linux-edge-runtime/actions/runs/50829510239) compared `2ad6100` and `21d54b2` on hosted Ubuntu 24.04. Each trial used one million tasks with no busy wait, one worker and queue capacity 256 to make reporting overhead easier to observe. Each build ran two warm-ups and seven measured trials.

| Median | Full sort | Rank selection | Change |
| --- | ---: | ---: | ---: |
| CPU time (s) | 0.938842 | 0.923571 | −1.63% |
| Peak RSS (KiB) | 11,180 | 11,188 | +8 KiB |
| P99 (µs) | 142.688 | 154.255 | +8.11% |
| Throughput (tasks/s) | 2,084,130 | 1,923,760 | −7.69% |

All four metrics stayed within the [configured limits](../evidence/drill/arm64/comparison.json). Percentile computation happens after task timing ends. It contributes to process CPU time but falls outside the throughput interval and individual latency measurements. This single hosted comparison cannot explain the P99 and throughput changes or establish an overall speedup.

### Isolating percentile computation

The [ARM64 job](https://github.com/Shanshan3133/sentinelrt-linux-edge-runtime/actions/runs/50829738972) passed [all nine CTest cases](../evidence/drill/native/tests.log). The [microbenchmark](../scripts/rank_bench.cpp) generates one million samples with a fixed seed, alternates execution order, excludes input copying from timing and checks both answers every round. After two warm-ups, the [14 measured rounds](../evidence/drill/native/ranks.csv) showed median computation time falling from 51.92 ms to 7.69 ms. The 85.2% reduction applies only to this calculation and sample distribution.

## Reproduce on an ARM64 board

On 64-bit Raspberry Pi OS or Ubuntu, install g++, CMake, Python 3.10+ and libgtest-dev. Run `bash scripts/arm64.sh` from the repository root. The script creates a fresh directory under `results/` with host information, board model when available, compiler version, CTest logs, workload measurements and the algorithm comparison. Record cooling, CPU frequency policy and background load separately. Physical Raspberry Pi and STM32 testing remains open.
