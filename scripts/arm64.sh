#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
[[ $(uname -sm) == "Linux aarch64" ]] || { echo "Requires ARM64 Linux" >&2; exit 2; }
out=$(mktemp -d -p "$(mkdir -p results && realpath results)" arm64.XXXXXXXX)
echo "Evidence directory: $out"
{
  uname -smr
  if [[ -r /proc/device-tree/model ]]; then
    tr -d '\0' </proc/device-tree/model
    echo
  fi
  if command -v git >/dev/null && git rev-parse --verify HEAD 2>/dev/null; then
    git diff --quiet HEAD || echo "modified tracked files"
  fi
  c++ --version
} > "$out/host.txt"
cmake -S . -B "$out/build" -DCMAKE_BUILD_TYPE=Release
cmake --build "$out/build" -j2
ctest --test-dir "$out/build" --output-on-failure --timeout 30 | tee "$out/tests.log"
python3 -m sentinelrt.cli bench --binary "$out/build/sentinel-runtime" \
  --tasks 1000000 --workers 1 --work-us 0 --warmup 2 --runs 7 \
  --runner-id arm64-local --output "$out/benchmark.json"
c++ -std=c++20 -O3 -Iinclude scripts/rank_bench.cpp -o "$out/build/rank-bench"
"$out/build/rank-bench" | tee "$out/ranks.csv"
