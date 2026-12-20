"""Strict measurement contracts; no silent pass for missing or invalid data."""
import math
import statistics

METRICS = ("cpu_s", "rss_kib", "p99_us", "throughput_tps")


def validate_result(result):
    if not isinstance(result, dict) or type(result.get("schema")) is not int or result.get("schema") != 1 or result.get("type") != "result":
        raise ValueError("unsupported runtime result")
    if not isinstance(result.get("rss_source", "rusage_legacy"), str) or result.get("rss_source", "rusage_legacy") not in {"proc_vmhwm", "rusage_legacy"}:
        raise ValueError("unknown RSS measurement source")
    for key in (*METRICS, "elapsed_s", "p50_us", "tasks"):
        value = result.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"missing/non-numeric metric: {key}")
        if not math.isfinite(value) or value <= 0:
            raise ValueError(f"metric must be finite and positive: {key}")
    if not isinstance(result["tasks"], int) or result["p50_us"] > result["p99_us"]:
        raise ValueError("invalid task count or percentiles")
    return result


def summarize(results, workload, machine):
    if not isinstance(results, list) or len(results) < 3:
        raise ValueError("at least three measured runs required")
    for result in results:
        validate_result(result)
    if len({r["tasks"] for r in results}) != 1:
        raise ValueError("inconsistent completed task counts")
    return {"schema": 1, "workload": workload, "machine": machine,
            "runs": results,
            "median": {key: statistics.median(r[key] for r in results) for key in METRICS}}


def validate_report(report):
    if not isinstance(report, dict) or type(report.get("schema")) is not int or report.get("schema") != 1 or not isinstance(report.get("workload"), dict):
        raise ValueError("invalid benchmark report")
    if not isinstance(report.get("machine"), dict) or not report["machine"]:
        raise ValueError("missing machine metadata")
    rebuilt = summarize(report.get("runs", []), report["workload"], report["machine"])
    source = report["workload"].get("rss_source", "rusage_legacy")
    if any(row.get("rss_source", "rusage_legacy") != source for row in report["runs"]):
        raise ValueError("RSS source metadata does not match raw runs")
    if report.get("median") != rebuilt["median"]:
        raise ValueError("stored summary does not match raw runs")
    return rebuilt


def compare(baseline, candidate, thresholds):
    baseline, candidate = validate_report(baseline), validate_report(candidate)
    if baseline["workload"] != candidate["workload"]:
        raise ValueError("workload mismatch; establish a matching baseline")
    if baseline["machine"] != candidate["machine"]:
        raise ValueError("machine/environment mismatch; use the same benchmark runner")
    if not isinstance(thresholds, dict) or set(thresholds) != set(METRICS):
        raise ValueError("thresholds must specify exactly all four metrics")
    rows = []
    for key in METRICS:
        limit = thresholds[key]
        if isinstance(limit, bool) or not isinstance(limit, (int, float)) or not math.isfinite(limit) or not 0 <= limit < 1:
            raise ValueError(f"invalid relative threshold: {key}")
        before, after = baseline["median"][key], candidate["median"][key]
        degradation = (after - before) / before
        if key == "throughput_tps":
            degradation = -degradation
        rows.append({"metric": key, "baseline": before, "candidate": after,
                     "degradation": degradation, "threshold": limit,
                     "regression": degradation > limit + 1e-12})
    return {"schema": 1, "regression": any(r["regression"] for r in rows), "metrics": rows}
