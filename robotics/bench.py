import json
import time
import tracemalloc
from sentinelrt.robotics import schedule

graph = {str(i): (i % 7, [] if i < 128 else [str(i-128)]) for i in range(256)}
expected = schedule(graph)
for policy in ("heap", "scan"):
    samples = []
    for _ in range(500):
        start = time.perf_counter_ns()
        result = schedule(graph, policy)
        samples.append(time.perf_counter_ns() - start)
        assert result == expected
    tracemalloc.start()
    schedule(graph, policy)
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    seconds = sum(samples) / 1e9
    print(json.dumps(dict(policy=policy, seconds=seconds, peak_python_bytes=peak,
                          tasks_s=len(graph)*len(samples)/seconds,
                          plan_p99_us=sorted(samples)[494]/1000)))
