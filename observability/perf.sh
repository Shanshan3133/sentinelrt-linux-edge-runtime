#!/usr/bin/env bash
set -euo pipefail
if [ "$#" -lt 1 ]; then
  echo "usage: bash observability/perf.sh COMMAND [ARGS...]" >&2
  exit 2
fi
exec perf stat -x, -e task-clock,context-switches,cpu-migrations,page-faults,cycles,instructions -- "$@"
