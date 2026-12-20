"""Offline synthetic Phase 2 timing. Run with python -m tests.benchmark_spatial."""
import argparse
import json
import math
import platform
import statistics
import time

import cv2
import numpy as np

from spatial_engine import analyze_spatial

from .spatial_helpers import dev, perception, three_terminal_groups


def dense_crop():
    devices = []
    for i in range(120):
        x = 20 + i * 40
        upper = [(f"u{i}-{k}", [x + 2 + k * 9, 230 - (k % 2) * 40,
                                 x + 9 + k * 9, 290 - (k % 2) * 40]) for k in range(4)]
        lower = [(f"l{i}-{k}", [x + 2 + k * 9, 610, x + 9 + k * 9, 670]) for k in range(4)]
        devices.append(dev([x, 300, x + 40, 600], f"T{i}", upper=upper, lower=lower))
    return perception(*devices, width=5000, height=1000)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", type=int, default=5)
    args = parser.parse_args()
    if not 1 <= args.runs <= 50:
        parser.error("--runs must be between 1 and 50")
    results = {}
    for name, p in (("three_groups", three_terminal_groups()), ("dense_120", dense_crop())):
        analyze_spatial(p)
        times = []
        for _ in range(args.runs):
            start = time.perf_counter()
            evidence = analyze_spatial(p)
            times.append(time.perf_counter() - start)
        times.sort()
        results[name] = {
            "devices": len(evidence.frames), "ferrules": evidence.summary.ferrules,
            "candidate_pairs": evidence.metrics.candidate_pairs_evaluated,
            "runs": args.runs, "median_s": round(statistics.median(times), 6),
            "p95_s": round(times[math.ceil(0.95 * len(times)) - 1], 6),
        }
    print(json.dumps({"python": platform.python_version(), "platform": platform.platform(),
                      "processor": platform.processor(), "numpy": np.__version__,
                      "opencv": cv2.__version__, "results": results}, indent=2))


if __name__ == "__main__":
    main()
