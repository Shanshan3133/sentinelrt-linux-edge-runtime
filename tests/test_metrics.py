import copy
import math
import unittest
from sentinelrt.metrics import METRICS, compare, summarize


def report(scale=1):
    row = {"schema": 1, "type": "result", "tasks": 1000, "elapsed_s": 1,
           "cpu_s": scale, "rss_kib": 1024 * scale, "p50_us": 20,
           "p99_us": 100 * scale, "throughput_tps": 1000 / scale}
    return summarize([copy.deepcopy(row) for _ in range(5)], {"tasks": 1000}, {"runner": "test"})


class RegressionTests(unittest.TestCase):
    def setUp(self):
        self.thresholds = dict.fromkeys(METRICS, .1)

    def test_identical_passes(self):
        self.assertFalse(compare(report(), report(), self.thresholds)["regression"])

    def test_slow_candidate_fails(self):
        result = compare(report(), report(1.3), self.thresholds)
        self.assertTrue(result["regression"])
        self.assertTrue(all(row["regression"] for row in result["metrics"]))

    def test_boundary_passes(self):
        self.assertFalse(compare(report(), report(1.1), self.thresholds)["regression"])

    def test_incomparable_workload_and_machine(self):
        for key in ("machine", "workload"):
            candidate = report(); candidate[key] = {"different": True}
            with self.assertRaises(ValueError):
                compare(report(), candidate, self.thresholds)

    def test_invalid_metrics_and_tampered_summary(self):
        for value in (None, True, -1, 0, math.inf, math.nan):
            candidate = report(); candidate["runs"][0]["p99_us"] = value
            with self.assertRaises(ValueError):
                compare(report(), candidate, self.thresholds)
        candidate = report(); candidate["median"]["cpu_s"] = 0
        with self.assertRaises(ValueError):
            compare(report(), candidate, self.thresholds)
        for source in (None, {}, "unknown"):
            candidate = report(); candidate["runs"][0]["rss_source"] = source
            with self.assertRaises(ValueError):
                compare(report(), candidate, self.thresholds)

    def test_missing_metric_or_threshold_fails_closed(self):
        candidate = report(); del candidate["runs"][0]["rss_kib"]
        with self.assertRaises(ValueError):
            compare(report(), candidate, self.thresholds)
        with self.assertRaises(ValueError):
            compare(report(), report(), {})

    def test_too_few_runs(self):
        candidate = report(); candidate["runs"] = candidate["runs"][:1]
        with self.assertRaises(ValueError):
            compare(report(), candidate, self.thresholds)
