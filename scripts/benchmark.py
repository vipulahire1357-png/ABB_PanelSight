"""Reproducible benchmark of pipeline variants A-E.

A  full-image baseline (coordinates in text, no server schema, concurrency 1, no cache)
B  tight cropping
C  tight cropping + Set-of-Mark
D  tight cropping + structured output
E  complete optimized pipeline (tight + SoM + structured + cache + concurrency=MAX_CONCURRENCY)

Default provider is the SIMULATED mock: latency/accuracy numbers then only validate plumbing and are
NOT model performance. Token counts and cost are reported only when the provider returns usage and
prices are supplied via PRICE_INPUT_PER_MTOK / PRICE_OUTPUT_PER_MTOK / PRICE_CACHED_PER_MTOK (verified
pricing must be provided by the user). Live runs send images to the configured provider:
    python scripts/benchmark.py --live --images <approved images with .truth.json ground truth>
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from panelsight.config import load_settings  # noqa: E402
from panelsight.inspection.pipeline import InspectionPipeline, PipelineOptions  # noqa: E402

VARIANTS = {
    "A_full_roi_baseline": (PipelineOptions("full_image", "coordinates", False, False), 1),
    "B_tight_crop": (PipelineOptions("tight", "coordinates", False, False), 1),
    "C_tight_som": (PipelineOptions("tight", "visual", False, False), 1),
    "D_tight_structured": (PipelineOptions("tight", "coordinates", True, False), 1),
    "E_full_optimized": (PipelineOptions("tight", "visual", True, True), None),
}
EXPECTED = {"panel_pass": "PASS", "panel_mismatch": "FAIL", "panel_glare": "REVIEW",
            "panel_missing_ferrule": "REVIEW", "panel_wrong_device_id": "FAIL"}


def pct(vals, q):
    if not vals:
        return None
    vals = sorted(vals)
    k = (len(vals) - 1) * q
    f = int(k)
    c = min(f + 1, len(vals) - 1)
    return round(vals[f] + (vals[c] - vals[f]) * (k - f), 4)


def label_accuracy(res, truth_path: Path):
    if not truth_path.is_file():
        return None, None
    from panelsight.imaging.coordinates import iou
    truth = [t for t in json.loads(truth_path.read_text(encoding="utf-8"))["items"] if t["kind"] == "ferrule" and t.get("readable", True)]
    cands = {c.candidate_id: c for c in res.candidates}
    hit = total = 0
    for t in truth:
        total += 1
        for o in res.observations:
            c = cands[o.candidate_id]
            if c.kind == "ferrule" and iou(c.bbox_xyxy_px, t["bbox"]) > 0.5 and o.detected_label == t["text"]:
                hit += 1
                break
    return hit, total


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", action="store_true", help="Use provider from .env (sends images!)")
    ap.add_argument("--images", nargs="*")
    ap.add_argument("--repeats", type=int, default=3)
    ap.add_argument("--mock-latency", type=float, default=0.05)
    args = ap.parse_args()
    tmp = Path(tempfile.mkdtemp(prefix="panelsight_bench_"))
    base_over = {"output_dir": tmp / "out", "db_path": tmp / "b.db", "log_dir": tmp / "logs"}
    if not args.live:
        base_over.update({"app_mode": "demo", "vision_provider": "mock", "mock_latency_s": args.mock_latency})
    images = [Path(p) for p in args.images] if args.images else sorted((ROOT / "sample_images").glob("*.png"))
    ref = ROOT / "references" / "example_reference.json"
    prices = {k: os.environ.get(k) for k in ("PRICE_INPUT_PER_MTOK", "PRICE_OUTPUT_PER_MTOK", "PRICE_CACHED_PER_MTOK")}
    report = {"simulated": not args.live, "repeats": args.repeats, "images": [p.name for p in images], "variants": {}}
    for vname, (opts, conc) in VARIANTS.items():
        over = dict(base_over)
        if conc:
            over["max_concurrency"] = conc
        s = load_settings(overrides=over, use_os_environ=args.live, env_file=None if args.live else Path("__none__"))
        totals, prep_t, api_lat, queue, reqs = [], [], [], [], 0
        tok = {"input": 0, "output": 0, "cached": 0, "thinking": 0, "reported": False}
        verdicts = {"PASS": 0, "FAIL": 0, "REVIEW": 0, "ERROR": 0}
        false_pass = false_fail = n_known = 0
        hit = tot = 0
        for _ in range(args.repeats):
            for img in images:
                pl = InspectionPipeline(s)
                t0 = time.perf_counter()
                prep = pl.prepare([img], ref, "bench", "BENCH", "P1", None, None, opts)
                prep_t.append(time.perf_counter() - t0)
                res = pl.run(prep, export=False)
                totals.append(time.perf_counter() - t0)
                verdicts[res.verdict.value] += 1
                exp = EXPECTED.get(img.stem)
                if exp:
                    n_known += 1
                    false_pass += res.verdict.value == "PASS" and exp != "PASS"
                    false_fail += res.verdict.value == "FAIL" and exp != "FAIL"
                h, t = label_accuracy(res, img.with_name(img.stem + ".truth.json"))
                if t:
                    hit += h
                    tot += t
                for m in res.request_metrics:
                    reqs += 1
                    api_lat.append(m.latency_s)
                    queue.append(m.queue_wait_s)
                    for k, f in (("input", m.input_tokens), ("output", m.output_tokens), ("cached", m.cached_tokens),
                                 ("thinking", m.thinking_tokens)):
                        if f is not None:
                            tok[k] += f
                            tok["reported"] = True
        n = len(totals)
        cost = "not measured"
        if tok["reported"] and prices["PRICE_INPUT_PER_MTOK"] and prices["PRICE_OUTPUT_PER_MTOK"]:
            cin, cout = float(prices["PRICE_INPUT_PER_MTOK"]), float(prices["PRICE_OUTPUT_PER_MTOK"])
            ccached = float(prices["PRICE_CACHED_PER_MTOK"] or cin)
            cost = round(((tok["input"] - tok["cached"]) * cin + tok["cached"] * ccached + tok["output"] * cout) / 1e6, 6)
        report["variants"][vname] = {
            "options": opts.as_dict(), "max_concurrency": s.max_concurrency, "inspections": n,
            "preprocess_s_mean": round(statistics.mean(prep_t), 4),
            "inspection_latency_p50_s": pct(totals, 0.5), "inspection_latency_p95_s": pct(totals, 0.95),
            "api_latency_p50_s": pct(api_lat, 0.5), "api_latency_p95_s": pct(api_lat, 0.95),
            "queue_delay_p95_s": pct(queue, 0.95), "api_requests": reqs,
            "tokens": {k: v for k, v in tok.items() if k != "reported"} if tok["reported"] else "not measured",
            "estimated_cost": cost,
            "exact_label_accuracy": round(hit / tot, 4) if tot else "not measured",
            "false_pass_rate": round(false_pass / n_known, 4) if n_known else "not measured",
            "false_fail_rate": round(false_fail / n_known, 4) if n_known else "not measured",
            "review_rate": round(verdicts["REVIEW"] / n, 4), "verdicts": verdicts,
        }
    out = ROOT / "output" / f"benchmark_{time.strftime('%Y%m%d_%H%M%S')}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    if report["simulated"]:
        print("\nNOTE: SIMULATED provider. Latency and accuracy validate pipeline plumbing only; they are NOT "
              "model performance. Tokens/cost are not measured.")
    print(f"Saved {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
