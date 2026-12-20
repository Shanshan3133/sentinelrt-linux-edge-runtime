#!/usr/bin/env bash
# Run inside a prepared Linux host/VM. Opt-in kernel features via environment.
set -euo pipefail
ulimit -c 0
mkdir -p results/acceptance
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build -j2
ctest --test-dir build --output-on-failure --timeout 60 2>&1 | tee results/acceptance/ctest.log
python3 -m unittest discover -s tests -v 2>&1 | tee results/acceptance/unit.log
python3 -m unittest discover -s integration -v 2>&1 | tee results/acceptance/integration.log
python3 -m sentinelrt.cli bench --binary build/sentinel-runtime --runs 5 --warmup 1 \
  --output results/acceptance/benchmark.json
python3 -m sentinelrt.cli compare results/acceptance/benchmark.json \
  results/acceptance/benchmark.json --output results/acceptance/comparison-selfcheck.json
if [ "${SENTINEL_OBSERVABILITY:-0}" = 1 ]; then
  python3 -m sentinelrt.cli observe --mode perf --output results/acceptance/perf.json \
    -- build/sentinel-runtime --tasks 10000
  python3 -m sentinelrt.cli observe --mode ebpf --output results/acceptance/ebpf.json \
    -- build/sentinel-runtime --tasks 10000
fi
echo 'Acceptance commands completed. Inspect logs for skips before claiming full coverage.'
