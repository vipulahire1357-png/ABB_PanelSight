"""Evaluate locally saved, independently labelled comparison cases."""
import argparse
from collections import Counter
import json
from pathlib import Path
import time

from comparison_engine import ComparisonEngine, load_config
from comparison_engine.evaluation import outcome_metrics
from .evaluate import contained, digest, read_dataset


def run(manifest_path, split, config=None):
    path = Path(manifest_path).resolve()
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if manifest.get("version") != "panelsight.comparison_dataset.v1":
        raise ValueError("Unsupported comparison manifest.")
    dataset_path = contained(path.parent, manifest["dataset"])
    _, samples = read_dataset(dataset_path)
    samples_by_id = {sample.id: sample for sample, _ in samples}
    engine = ComparisonEngine(load_config(config))
    confusion, categories = Counter(), {}
    seen, latencies = set(), []
    for case in manifest["cases"]:
        ident = case["sample_id"]
        if ident in seen or ident not in samples_by_id:
            raise ValueError("Unknown or duplicate comparison sample.")
        seen.add(ident)
        if samples_by_id[ident].split != split:
            continue
        expected = case["expected_status"]
        if expected not in ("PASS", "FAIL", "INCOMPLETE", "REVIEW", "ERROR"):
            raise ValueError("Invalid ground-truth status.")
        paths = [contained(path.parent, case[name]) for name in
                 ("reference_metadata", "inspection_metadata", "reference_image", "inspection_image")]
        if digest(paths[3]) != samples_by_id[ident].sha256:
            raise ValueError("Comparison image does not bind to the annotated sample.")
        start = time.perf_counter()
        result = engine.compare(*paths)
        latencies.append((time.perf_counter() - start) * 1000)
        confusion[(expected, result.status.value)] += 1
        expected_codes = Counter(case.get("expected_defects", []))
        predicted_codes = Counter(item.code for item in result.defects)
        for code in expected_codes.keys() | predicted_codes.keys():
            counts = categories.setdefault(code, Counter())
            a, b = expected_codes[code], predicted_codes[code]
            counts.update(tp=min(a, b), fp=max(0, b-a), fn=max(0, a-b))
    if seen != set(samples_by_id):
        raise ValueError("Every annotated sample requires a comparison case.")
    if not latencies:
        raise ValueError("The selected split has no comparison cases.")
    from statistics import mean, median
    from math import ceil
    latencies.sort()
    return {"split": split, "samples": len(latencies), "config_digest": engine.config.digest(),
            **outcome_metrics(confusion), "status_confusion": {f"{a}->{b}": n for (a, b), n in sorted(confusion.items())},
            "defects": {k: {**v, "precision": v["tp"]/(v["tp"]+v["fp"]) if v["tp"]+v["fp"] else None,
                            "recall": v["tp"]/(v["tp"]+v["fn"]) if v["tp"]+v["fn"] else None}
                        for k, v in sorted(categories.items())},
            "latency_ms": {"mean": mean(latencies), "median": median(latencies),
                           "p95": latencies[ceil(.95*len(latencies))-1] if len(latencies) >= 20 else None,
                           "max": max(latencies)}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--split", choices=["calibration", "validation", "test"], required=True)
    parser.add_argument("--config")
    args = parser.parse_args()
    try:
        print(json.dumps(run(args.manifest, args.split, args.config), indent=2))
    except (ValueError, OSError, KeyError, TypeError) as exc:
        parser.exit(1, f"Comparison validation failed ({type(exc).__name__}).\n")


if __name__ == "__main__":
    main()
