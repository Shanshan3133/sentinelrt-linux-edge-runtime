#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
for attempt in 1 2 3 4; do
    timeout -k 3 3600 python3 -m robotics.node && exit 0
    sleep "$attempt"
done
exit 1
