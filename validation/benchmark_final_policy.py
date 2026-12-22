"""Time identical offline, signed synthetic comparisons without calling ABBY."""
import argparse
from dataclasses import replace
import json
from math import ceil
from statistics import mean, median
from time import perf_counter

from hierarchical_comparison import compare_hierarchical
from hierarchical_comparison.synthetic import build_case, terminal_group, with_signature


def run(repetitions=20):
    if repetitions < 1:
        raise ValueError("Repetitions must be positive.")
    rows = []
    for count in (1, 5):
        reference = [terminal_group(100 + 150*i, 220 + 150*i, f"X{i+1}",
                     [f"-X{i+1}-1", f"-X{i+1}-2"], [f"-X{i+1}-3", f"-X{i+1}-4"])
                     for i in range(count)]
        for kind in ("match", "wrong_label"):
            observed = list(reference)
            if kind == "wrong_label":
                observed[0] = replace(observed[0], label="X99")
            case = with_signature(build_case(reference, observed, tag=f"bench-{count}-{kind}"), reference)
            def compare():
                return compare_hierarchical(**case.kwargs, created_at="2026-01-01T00:00:00Z")
            for _ in range(2):
                compare()
            times, outcomes = [], {}
            for _ in range(repetitions):
                start = perf_counter()
                result = compare()
                times.append((perf_counter() - start) * 1000)
                status = result.status.value
                outcomes[status] = outcomes.get(status, 0) + 1
            times.sort()
            rows.append({"devices": count, "case": kind, "runs": repetitions, "status_counts": outcomes,
                         "mean_ms": round(mean(times), 3), "median_ms": round(median(times), 3),
                         "p95_ms": round(times[ceil(.95 * repetitions)-1], 3) if repetitions >= 20 else None})
    return {"scope": "offline synthetic comparison only", "abby_calls": 0, "rows": rows}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=20)
    print(json.dumps(run(parser.parse_args().runs), indent=2))
