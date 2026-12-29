"""Dependency-aware dispatch for small sensor processing graphs."""
from collections import defaultdict, deque
from functools import lru_cache
from threading import Lock
import heapq
import math


class Ring:
    def __init__(self, capacity):
        if capacity < 1:
            raise ValueError("positive capacity required")
        self.data = deque(maxlen=capacity)
        self.lock = Lock()
        self.dropped = 0

    def push(self, item):
        with self.lock:
            self.dropped += len(self.data) == self.data.maxlen
            self.data.append(item)

    def drain(self):
        with self.lock:
            batch = list(self.data)
            self.data.clear()
            return batch


def schedule(graph, policy="heap"):
    """Map task to (priority, dependencies). Lower numbers run first."""
    if policy not in ("heap", "scan"):
        raise ValueError(policy)
    pending, state, children = {}, {}, defaultdict(list)
    ready = []
    for name, (priority, deps) in graph.items():
        pending[name] = len(deps)
        state[name] = "waiting" if deps else "ready"
        if not deps:
            ready.append((priority, name))
        for dep in deps:
            if dep not in graph:
                raise ValueError(f"missing dependency: {dep}")
            children[dep].append(name)
    if policy == "heap":
        heapq.heapify(ready)
    order = []
    while ready:
        if policy == "heap":
            _, name = heapq.heappop(ready)
        else:
            item = min(ready)
            ready.remove(item)
            _, name = item
        order.append(name)
        state[name] = "scheduled"
        for child in children[name]:
            pending[child] -= 1
            if not pending[child]:
                state[child] = "ready"
                item = (graph[child][0], child)
                if policy == "heap":
                    heapq.heappush(ready, item)
                else:
                    ready.append(item)
    if len(order) != len(state):
        raise ValueError("dependency cycle")
    return order


@lru_cache(maxsize=8)
def directions(count, start, step):
    return tuple(math.cos(start + i * step) for i in range(count))


def summarize(kind, msg):
    if kind == "imu":
        a = msg.linear_acceleration
        return math.hypot(a.x, a.y, a.z)
    angles = directions(len(msg.ranges), msg.angle_min, msg.angle_increment)
    return min((r * c for r, c in zip(msg.ranges, angles)
                if c > 0 and math.isfinite(r) and msg.range_min <= r <= msg.range_max),
               default=None)
