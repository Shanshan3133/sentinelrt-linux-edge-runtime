import unittest
from sentinelrt.robotics import Ring, schedule, directions


class Robotics(unittest.TestCase):
    def test_dispatch(self):
        for policy in ("heap", "scan"):
            graph = {"z": (1, []), "a": (1, []), "b": (0, ["a"])}
            self.assertEqual(schedule(graph, policy), ["a", "b", "z"])
            for broken in ({"x": (1, ["x"])}, {"x": (0, ["y"])}):
                with self.assertRaises(ValueError):
                    schedule(broken, policy)

    def test_overflow(self):
        ring = Ring(2)
        for i in range(3):
            ring.push(i)
        self.assertEqual((ring.drain(), ring.dropped, ring.drain()), ([1, 2], 1, []))

    def test_cache(self):
        self.assertIs(directions(2, 0, 1), directions(2, 0, 1))
