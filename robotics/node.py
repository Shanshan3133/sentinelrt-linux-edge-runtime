from concurrent.futures import ThreadPoolExecutor
import time

import rclpy
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import Imu, LaserScan

from sentinelrt.robotics import Ring, schedule, summarize


def main():
    rclpy.init()
    node = Node("sentinel_sensors")
    buffers = {"imu": Ring(256), "scan": Ring(32)}
    seen = dict.fromkeys(buffers, time.monotonic())

    def receive(kind, msg):
        seen[kind] = time.monotonic()
        buffers[kind].push(msg)

    for kind, cls in (("imu", Imu), ("scan", LaserScan)):
        node.create_subscription(cls, "/" + kind, lambda msg, k=kind: receive(k, msg),
                                 qos_profile_sensor_data)
    plan = schedule({"imu": (0, []), "scan": (1, []), "report": (0, ["imu", "scan"])})
    with ThreadPoolExecutor(2) as pool:
        def process(kind):
            return [summarize(kind, m) for m in buffers[kind].drain()]

        def tick():
            futures = {}
            for kind in plan:
                if kind == "report":
                    for key, future in futures.items():
                        values = future.result(timeout=2)
                        if values:
                            node.get_logger().info(
                                f"{key} n={len(values)} last={values[-1]} dropped={buffers[key].dropped}")
                else:
                    if time.monotonic() - seen[kind] > 10:
                        raise RuntimeError(f"stale /{kind}")
                    futures[kind] = pool.submit(process, kind)
        node.create_timer(0.5, tick)
        try:
            rclpy.spin(node)
        finally:
            node.destroy_node()
            rclpy.try_shutdown()


if __name__ == "__main__":
    main()
