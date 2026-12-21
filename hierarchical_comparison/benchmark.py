"""Module L - reproducible validation and pilot benchmark.

Two parts:

1. ``evaluate`` / ``perception_metrics``: metric definitions for independently reviewed ground
   truth (pilot data). They never produce numbers without ground truth.
2. ``run_synthetic_suite``: an offline engineering regression that runs Phase 4 (provisional
   and administrator-confirmed terminals) and Phase 5 on identical synthetic ground truth.
   Synthetic results validate decision logic only; they are not visual accuracy.

CLI (new output paths only):
    python -m hierarchical_comparison.benchmark synthetic --out NEW_DIR
    python -m hierarchical_comparison.benchmark evaluate --cases CASES.json --out NEW_FILE.json
"""
from __future__ import annotations

import argparse
import json
import statistics
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Iterable

DEFECT_EQUIVALENTS = {"FERRULE_WRONG_ROW": "WRONG_TERMINAL_POSITION", "FERRULE_WRONG_DEVICE": "WRONG_TERMINAL_POSITION",
                      "WRONG_DEVICE_LABEL": "WRONG_DEVICE_ID", "SWAPPED_DEVICE_LABELS": "WRONG_DEVICE_ID"}


@dataclass
class GroundTruth:
    case_id: str
    device_types: list[str]
    expected_verdict: str                      # PASS or FAIL: the physical truth
    defects: list[str] = field(default_factory=list)
    observable: bool = True                    # False when the image cannot support an automatic verdict
    category: str = "clean"


@dataclass
class Outcome:
    truth: GroundTruth
    status: str
    defects: list[str]
    incomplete_reasons: list[str]
    latency_ms: float
    ai_calls: int = 1                          # one primary inference per crop; comparison adds none


def _rate(num, den):
    return None if den == 0 else round(num / den, 4)


def evaluate(outcomes: Iterable[Outcome]) -> dict:
    """Verdict, defect and operational metrics. Rates are None when undefined (no samples)."""
    outcomes = list(outcomes)
    good = [o for o in outcomes if o.truth.expected_verdict == "PASS"]
    bad = [o for o in outcomes if o.truth.expected_verdict == "FAIL"]
    good_obs = [o for o in good if o.truth.observable]
    status = Counter("INCOMPLETE" if o.status == "REVIEW" else o.status for o in outcomes)
    metrics = {
        "cases": len(outcomes), "status_counts": dict(sorted(status.items())),
        "false_pass_rate": _rate(sum(o.status == "PASS" for o in bad), len(bad)),
        "false_fail_rate": _rate(sum(o.status == "FAIL" for o in good), len(good)),
        "unnecessary_incomplete_rate": _rate(sum(o.status in ("INCOMPLETE", "REVIEW") for o in good_obs), len(good_obs)),
        "pass_rate_on_correct_observable": _rate(sum(o.status == "PASS" for o in good_obs), len(good_obs)),
        "defect_detection_rate": _rate(sum(o.status == "FAIL" for o in bad), len(bad)),
        "defect_deferral_rate": _rate(sum(o.status in ("INCOMPLETE", "REVIEW") for o in bad), len(bad)),
        "error_rate": _rate(status.get("ERROR", 0), len(outcomes)),
        "ai_calls_per_image": _rate(sum(o.ai_calls for o in outcomes), len(outcomes)),
    }
    lat = sorted(o.latency_ms for o in outcomes)
    if lat:
        metrics["comparison_latency_ms"] = {"median": round(statistics.median(lat), 3),
                                            "p95": round(lat[min(len(lat) - 1, int(0.95 * len(lat)))], 3),
                                            "max": round(lat[-1], 3)}
        metrics["comparison_throughput_per_s"] = round(1000.0 / max(statistics.mean(lat), 1e-9), 1)
    per_code = defaultdict(lambda: {"tp": 0, "fp": 0, "fn": 0})
    for o in outcomes:
        truth = Counter(DEFECT_EQUIVALENTS.get(c, c) for c in o.truth.defects)
        pred = Counter(DEFECT_EQUIVALENTS.get(c, c) for c in o.defects)
        for code in set(truth) | set(pred):
            tp = min(truth[code], pred[code])
            per_code[code]["tp"] += tp
            per_code[code]["fp"] += pred[code] - tp
            per_code[code]["fn"] += truth[code] - tp
    metrics["defects"] = {c: {**v, "precision": _rate(v["tp"], v["tp"] + v["fp"]), "recall": _rate(v["tp"], v["tp"] + v["fn"])}
                          for c, v in sorted(per_code.items())}
    by_type = defaultdict(list)
    for o in outcomes:
        for t in sorted(set(o.truth.device_types)):
            by_type[t].append(o)
    metrics["by_device_type"] = {t: _summary(v) for t, v in sorted(by_type.items())}
    by_cat = defaultdict(list)
    for o in outcomes:
        by_cat[o.truth.category].append(o)
    metrics["by_category"] = {c: _summary(v) for c, v in sorted(by_cat.items())}
    return metrics


def _summary(items):
    good = [o for o in items if o.truth.expected_verdict == "PASS"]
    bad = [o for o in items if o.truth.expected_verdict == "FAIL"]
    return {"cases": len(items), "status_counts": dict(sorted(Counter("INCOMPLETE" if o.status == "REVIEW" else o.status for o in items).items())),
            "false_pass": sum(o.status == "PASS" for o in bad), "false_fail": sum(o.status == "FAIL" for o in good),
            "incomplete_on_correct": sum(o.status in ("INCOMPLETE", "REVIEW") for o in good)}


# ---------------------------------------------------------------- perception metrics for pilot ground truth
def _iou(a, b):
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def _greedy(pred, truth, key_box, threshold):
    pairs = sorted(((_iou(key_box(p), key_box(t)), i, j) for i, p in enumerate(pred) for j, t in enumerate(truth)
                    if key_box(p) and key_box(t)), reverse=True)
    used_p, used_t, out = set(), set(), []
    for score, i, j in pairs:
        if score < threshold:
            break
        if i not in used_p and j not in used_t:
            used_p.add(i); used_t.add(j); out.append((i, j))
    return out


def perception_metrics(perception: dict, truth: dict, *, iou_threshold: float = 0.5) -> dict:
    """Compare one panelsight.perception.v2 record with reviewed ground truth.

    Ground truth: {"devices": [{"id", "type", "box_px", "label", "ferrules": [{"box_px", "text", "row"}]}]}
    """
    pdev = [*perception.get("devices", []), *perception.get("partial_devices", [])]
    tdev = truth.get("devices", [])
    dmatch = _greedy(pdev, tdev, lambda d: (d.get("device") or {}).get("box_px") if "device" in d else d.get("box_px"),
                     iou_threshold)
    pf = [(f, d["obs_id"], row) for d in pdev for row in ("upper", "lower") for f in d.get(row, [])]
    pf += [(f, None, None) for d in pdev for f in d.get("unassigned", [])] + [(f, None, None) for f in perception.get("unassigned", [])]
    tf = [(f, t["id"], f.get("row")) for t in tdev for f in t.get("ferrules", [])]
    fmatch = _greedy(pf, tf, lambda x: x[0].get("box_px"), iou_threshold)
    dmap = {pdev[i]["obs_id"]: tdev[j]["id"] for i, j in dmatch}
    label_ok = sum(1 for i, j in dmatch if (pdev[i]["device_id"].get("text") or "") == (tdev[j].get("label") or ""))
    ocr_ok = sum(1 for i, j in fmatch if (pf[i][0].get("text") or "") == (tf[j][0].get("text") or ""))
    assoc_ok = sum(1 for i, j in fmatch if pf[i][1] is not None and dmap.get(pf[i][1]) == tf[j][1] and pf[i][2] == tf[j][2])
    return {"device_precision": _rate(len(dmatch), len(pdev)), "device_recall": _rate(len(dmatch), len(tdev)),
            "device_type_accuracy": _rate(sum(pdev[i]["device_type"] == tdev[j]["type"] for i, j in dmatch), len(dmatch)),
            "device_label_exact": _rate(label_ok, len(dmatch)),
            "ferrule_precision": _rate(len(fmatch), len(pf)), "ferrule_recall": _rate(len(fmatch), len(tf)),
            "ferrule_ocr_exact": _rate(ocr_ok, len(fmatch)), "association_accuracy": _rate(assoc_ok, len(fmatch)),
            "counts": {"pred_devices": len(pdev), "true_devices": len(tdev), "pred_ferrules": len(pf), "true_ferrules": len(tf)}}


# ---------------------------------------------------------------- synthetic suite
def _catalogue():
    from .synthetic import DeviceSpec, FerruleSpec, ferrules, jitter_devices, terminal_group as tg, transform_devices

    def two(up1=("-X1-1", "-X1-2"), up2=("-X2-1", "-X2-2"), lo1=("-X1-3", "-X1-4"), lo2=("-X2-3", "-X2-4"), labels=("X1", "X2"), **k):
        return [tg(100, 200, labels[0], list(up1), list(lo1), **k), tg(200, 300, labels[1], list(up2), list(lo2))]

    def fuses(texts=("F201", "F202", "F203", "F204", "F205"), upper=None):
        out = []
        for i, label in enumerate(texts):
            x = 100 + i * 60
            out.append(DeviceSpec("fuse", (x, 300, x + 60, 600), label,
                                  upper=ferrules(x, x + 60, 1, 220, 290, [upper[i] if upper else f"-{label}-1"], margin=12),
                                  lower=ferrules(x, x + 60, 1, 610, 680, [f"-{label}-2"], margin=12),
                                  upper_positions=1, lower_positions=1))
        return out

    def mcb(label="FCM10", up=("-FCM10-1", "-FCM10-3", "-FCM10-5")):
        return [DeviceSpec("mcb", (200, 300, 500, 700), label, upper=ferrules(200, 500, 3, 220, 290, list(up), margin=10),
                           lower=ferrules(200, 500, 3, 710, 780, ["-FCM10-2", "-FCM10-4", "-FCM10-6"], margin=10),
                           upper_positions=3, lower_positions=3)]

    def bz(texts1, texts2):
        def g(x0, x1, label, texts):
            return DeviceSpec("terminal_block", (x0, 300, x1, 600), label, upper=ferrules(x0, x1, 6, 230, 290, texts, margin=2),
                              upper_positions=6, lower_positions=0)
        return [g(100, 200, "X1", texts1), g(200, 300, "X2", texts2)]

    def stacked(texts):
        up = tuple(FerruleSpec(t, (110, y0, 190, y0 + 28)) for t, y0 in zip(texts, (232, 262)) if t)
        return [DeviceSpec("terminal_block", (100, 300, 200, 600), "X1", upper=up, upper_positions=1, lower_positions=0)]

    tb, fu, mc = ["terminal_block"], ["fuse"], ["mcb"]
    n1 = [f"-X1-{i}" for i in range(1, 7)]
    n2 = [f"-X2-{i}" for i in range(1, 7)]
    bz_own = [{"obs_id": "D01-U06", "device_obs_id": "D01", "row": "upper"},
              {"obs_id": "D02-U01", "device_obs_id": "D02", "row": "upper"}]
    occluded = two()
    occluded[0] = replace(occluded[0], upper=(occluded[0].upper[0], replace(occluded[0].upper[1], text=None, status="occluded")))
    cases = [
        ("clean_mcb", mc, "PASS", [], True, "clean", mcb(), mcb(), {}),
        ("clean_tb_two", tb, "PASS", [], True, "clean", two(), two(), {}),
        ("clean_fuse_five", fu, "PASS", [], True, "clean", fuses(), fuses(), {}),
        ("clean_tb_boundary_zone", tb, "PASS", [], True, "clean", bz(n1, n2), bz(n1, n2), {"ownership": bz_own}),
        ("clean_repeated_ids", tb, "PASS", [], True, "clean", [tg(100, 400, "X1", ["-X1-1", "-X1-1", "-X1-2"])],
         [tg(100, 400, "X1", ["-X1-1", "-X1-1", "-X1-2"])], {}),
        ("clean_multi_capacity", tb, "PASS", [], True, "clean", stacked(["P", "Q"]), stacked(["Q", "P"]), {}),
        ("clean_translated_resized", fu, "PASS", [], True, "geometry", fuses(), transform_devices(fuses(), dx=-80, dy=50),
         {"insp_size": (700, 900)}),
        ("clean_scaled_rotated", tb, "PASS", [], True, "geometry", two(),
         transform_devices(two(), scale=1.25, dx=60, dy=-40, angle_deg=3.0, centre=(500, 500)),
         {"insp_size": (1300, 1200), "inspection_orientations": {"D01": 3.0, "D02": 3.0}}),
        ("clean_mild_quality", tb, "PASS", [], True, "quality", two(), two(),
         {"inspection_quality": {"blur_score": 45.0, "warnings": ["blur_below_threshold"]}}),
        *[(f"clean_jitter_{s}", tb, "PASS", [], True, "variation", two(), jitter_devices(two(), s, du_px=3, dv_px=5), {})
          for s in range(8)],
        ("degraded_occluded_ferrule", tb, "PASS", [], False, "degraded", two(), occluded, {}),
        ("degraded_severe_quality", tb, "PASS", [], False, "degraded", two(), two(),
         {"inspection_quality": {"blur_score": 5.0, "warnings": ["blur_below_threshold"]}}),
        ("degraded_rotated_no_orientation", tb, "PASS", [], True, "degraded", two(),
         transform_devices(two(), angle_deg=6.0, centre=(500, 500)), {}),
        ("defect_wrong_label", tb, "FAIL", ["WRONG_DEVICE_LABEL"], True, "label", two(), two(labels=("X7", "X2")), {}),
        ("defect_swapped_labels", tb, "FAIL", ["SWAPPED_DEVICE_LABELS"], True, "label", two(), two(labels=("X2", "X1")), {}),
        ("defect_missing_label", tb, "FAIL", ["MISSING_DEVICE_LABEL"], True, "label", two(),
         [replace(two()[0], label=None, label_state="absent"), two()[1]], {}),
        ("defect_wrong_ferrule_id", tb, "FAIL", ["WRONG_FERRULE_ID"], True, "ferrule", two(), two(up2=("-X2-1", "-X2-9")), {}),
        ("defect_swapped_ferrules", tb, "FAIL", ["SWAPPED_FERRULES"], True, "ferrule", two(), two(up1=("-X1-2", "-X1-1")), {}),
        ("defect_swapped_lower", mc, "FAIL", ["SWAPPED_FERRULES"], True, "ferrule", mcb(), mcb(up=("-FCM10-3", "-FCM10-1", "-FCM10-5")), {}),
        ("defect_incorrect_position", tb, "FAIL", ["WRONG_TERMINAL_POSITION"], True, "ferrule",
         [tg(100, 400, "X1", ["A", "B", "C", None])], [tg(100, 400, "X1", ["A", "B", None, "C"])], {}),
        ("defect_wrong_device", tb, "FAIL", ["FERRULE_WRONG_DEVICE"], True, "ferrule", two(),
         [tg(100, 200, "X1", ["-X1-1", "-X2-2"], ["-X1-3", "-X1-4"]), tg(200, 300, "X2", ["-X2-1", None], ["-X2-3", "-X2-4"])], {}),
        ("defect_extra_ferrule", tb, "FAIL", ["EXTRA_FERRULE"], True, "ferrule", [tg(100, 400, "X1", ["A", "B", None])],
         [tg(100, 400, "X1", ["A", "B", "C"])], {}),
        ("defect_missing_ferrule", tb, "FAIL", ["MISSING_FERRULE"], True, "absence", two(),
         [two()[0], tg(200, 300, "X2", ["-X2-1", "-X2-2"], ["-X2-3", "-X2-4"], skip_up=(1,))], {}),
        ("defect_missing_device", fu, "FAIL", ["MISSING_DEVICE"], True, "absence", fuses(("F1", "F2", "F3")), fuses(("F1", "F2")), {}),
        ("defect_extra_device", fu, "FAIL", ["EXTRA_DEVICE"], True, "device", fuses(("F1", "F2")), fuses(("F1", "F2", "F3")), {}),
        ("defect_duplicate_id", tb, "FAIL", ["WRONG_FERRULE_ID"], True, "ferrule", two(), two(up1=("-X1-1", "-X1-1")), {}),
        ("defect_fuse_wrong_id", fu, "FAIL", ["WRONG_FERRULE_ID"], True, "ferrule", fuses(),
         fuses(upper=["-F201-1", "-F202-1", "-F999-1", "-F204-1", "-F205-1"]), {}),
    ]
    return [(GroundTruth(cid, types, verdict, defects, observable, cat), ref, insp, opts)
            for cid, types, verdict, defects, observable, cat, ref, insp, opts in cases]


def _outcome(truth, result, ms):
    return Outcome(truth, result.status.value, sorted(f.code for f in result.findings if f.category == "defect"),
                   sorted(f.code for f in result.findings if f.category == "incomplete"), ms)


def run_synthetic_suite() -> dict:
    from .engine import compare_hierarchical
    from .synthetic import build_case, with_signature
    variants = {"phase4_provisional": [], "phase4_admin_terminals": [], "phase5_signature": []}
    rows = []
    for truth, ref, insp, opts in _catalogue():
        opts = dict(opts)
        ownership = opts.pop("ownership", ())
        record = {"case_id": truth.case_id, "truth": truth.expected_verdict, "truth_defects": truth.defects}
        for name, admin, signed in (("phase4_provisional", False, False), ("phase4_admin_terminals", True, False),
                                    ("phase5_signature", False, True)):
            case = build_case(ref, insp, admin=admin, tag=f"{truth.case_id}-{name}", **opts)
            if signed:
                case = with_signature(case, ref, ownership=ownership)
            t0 = time.perf_counter()
            result = compare_hierarchical(**case.kwargs, created_at="2026-01-01T00:00:00Z")
            ms = (time.perf_counter() - t0) * 1000
            out = _outcome(truth, result, ms)
            variants[name].append(out)
            record[name] = {"status": out.status, "defects": out.defects, "incomplete_reasons": sorted(set(out.incomplete_reasons))}
        rows.append(record)
    return {"scope": "Synthetic engineering regression. Not a measurement of visual accuracy.",
            "variants": {k: evaluate(v) for k, v in variants.items()}, "cases": rows}


def _markdown(report: dict) -> str:
    lines = ["# Synthetic comparison benchmark", "", report["scope"], "",
             "| Metric | Phase 4 provisional | Phase 4 admin terminals | Phase 5 signature |", "| --- | --- | --- | --- |"]
    keys = ["cases", "false_pass_rate", "false_fail_rate", "unnecessary_incomplete_rate", "pass_rate_on_correct_observable",
            "defect_detection_rate", "defect_deferral_rate", "error_rate", "ai_calls_per_image"]
    v = report["variants"]
    for k in keys:
        lines.append(f"| {k} | " + " | ".join(str(v[n].get(k)) for n in ("phase4_provisional", "phase4_admin_terminals",
                                                                          "phase5_signature")) + " |")
    lines += ["", "| Case | Truth | Phase 4 provisional | Phase 4 admin | Phase 5 |", "| --- | --- | --- | --- | --- |"]
    for r in report["cases"]:
        cell = lambda n: f"{r[n]['status']} {','.join(r[n]['defects'])}".strip()
        lines.append(f"| {r['case_id']} | {r['truth']} {','.join(r['truth_defects'])} | {cell('phase4_provisional')} | "
                     f"{cell('phase4_admin_terminals')} | {cell('phase5_signature')} |")
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="hierarchical_comparison.benchmark")
    sub = parser.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("synthetic")
    s.add_argument("--out", required=True)
    e = sub.add_parser("evaluate")
    e.add_argument("--cases", required=True, help="JSON list of {truth: GroundTruth fields, status, defects, incomplete_reasons, latency_ms, ai_calls}")
    e.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    if args.cmd == "synthetic":
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=False)
        report = run_synthetic_suite()
        (out / "synthetic_benchmark.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        (out / "synthetic_benchmark.md").write_text(_markdown(report), encoding="utf-8")
        print(_markdown(report))
        return 0
    data = json.loads(Path(args.cases).read_text("utf-8"))
    outcomes = [Outcome(GroundTruth(**c["truth"]), c["status"], c.get("defects", []), c.get("incomplete_reasons", c.get("reviews", [])),
                        float(c.get("latency_ms", 0)), int(c.get("ai_calls", 1))) for c in data]
    out = Path(args.out)
    if out.exists():
        raise SystemExit("Output path already exists")
    out.write_text(json.dumps(evaluate(outcomes), indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
