"""Evaluate independently labelled, hash-bound comparison exports for a shadow pilot."""
import argparse
from collections import Counter
import hashlib
import json
from math import ceil, isfinite
from pathlib import Path
from statistics import mean

from inspection_engine.quality_policy import DEFECT_CODES
from webapp.services.reporting import parse_report


def ratio(a, b):
    return round(a / b, 6) if b else None


def finding_key(code, device_key, row, slots=(), observed_ids=()):
    """Match independently labelled findings at the same device and position."""
    return (code, device_key, row, tuple(sorted(slots)), tuple(sorted(observed_ids)))


def labelled_findings(items):
    result = Counter()
    for item in items:
        code, device, row = item["code"], item.get("device_key"), item["row"]
        slots, observed = item.get("slot_ids", []), item.get("observed_ids", [])
        if (code not in DEFECT_CODES or (device is not None and not isinstance(device, str))
                or row not in ("upper", "lower", "label", "device", "global")
                or not isinstance(slots, list) or not isinstance(observed, list)
                or any(not isinstance(v, str) for v in [*slots, *observed])):
            raise ValueError("Invalid localized ground truth.")
        result[finding_key(code, device, row, slots, observed)] += 1
    return result


def report_findings(report):
    if hasattr(report, "findings"):
        devices = {d.reference_device_obs_id: d.reference_device_key for d in report.devices
                   if d.reference_device_obs_id}
        for f in report.findings:
            if f.category != "defect":
                continue
            code = "WRONG_DEVICE_LABEL" if f.code == "WRONG_DEVICE_ID" else f.code
            if code not in DEFECT_CODES:
                continue
            device = devices.get(f.reference_device_obs_id)
            if code == "EXTRA_DEVICE" and f.inspection_device_obs_id:
                device = "observed:" + f.inspection_device_obs_id
            observed = f.observed_obs_ids if code == "EXTRA_FERRULE" and not f.slot_ids else []
            yield finding_key(code, device, f.row, f.slot_ids, observed)
    else:
        for f in report.defects:
            code = "WRONG_DEVICE_LABEL" if f.code == "WRONG_DEVICE_ID" else f.code
            if code in DEFECT_CODES:
                row = "label" if f.row == "device_id" else f.row
                slots = [f"position:{f.position_index}"] if f.position_index else []
                yield finding_key(code, None, row, slots)


def evaluate(manifest_path):
    path = Path(manifest_path).resolve()
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if manifest.get("version") != "panelsight.pilot.v1":
        raise ValueError("Unsupported pilot manifest.")
    cases = manifest["cases"]
    if not cases:
        raise ValueError("The pilot has no cases.")
    seen, confusion, defects, actions = set(), Counter(), {c: Counter() for c in DEFECT_CODES}, Counter()
    totals, measured, latency = Counter(), Counter(), {"comparison_ms": [], "panel_ms": []}
    localized = all("expected_findings" in case for case in cases)
    for case in cases:
        key = case["id"]
        if key in seen or case["expected_status"] not in ("PASS", "FAIL"):
            raise ValueError("Duplicate case or invalid ground truth.")
        seen.add(key)
        truth = Counter(case["expected_defects"])
        if set(truth) - DEFECT_CODES:
            raise ValueError("Ground truth contains an unknown defect.")
        if case["expected_status"] == "PASS" and truth:
            raise ValueError("A matching ground-truth case cannot contain defects.")
        expected_locations = labelled_findings(case["expected_findings"]) if "expected_findings" in case else None
        if expected_locations is not None and Counter(k[0] for k in expected_locations.elements()) != truth:
            raise ValueError("Localized ground truth must match expected_defects.")
        for numerator, denominator in (("devices_detected", "devices_expected"),
                                       ("ferrules_detected", "ferrules_expected"), ("ocr_correct", "ocr_total")):
            if numerator in case and denominator in case and case[numerator] > case[denominator]:
                raise ValueError("Coverage counts must represent matched ground-truth objects.")
        predicted, found, found_locations = "ERROR", Counter(), Counter()
        if case.get("report"):
            file = (path.parent / case["report"]).resolve()
            if path.parent not in file.parents:
                raise ValueError("Report must be inside the pilot directory.")
            try:
                raw = file.read_bytes()
                if hashlib.sha256(raw).hexdigest() != case["report_sha256"]:
                    raise ValueError("Report hash mismatch.")
                report = parse_report(raw)
                predicted = report.status.value
                found_locations = Counter(report_findings(report))
                found = Counter(k[0] for k in found_locations.elements())
            except (OSError, ValueError, KeyError, TypeError):
                predicted, found, found_locations = "ERROR", Counter(), Counter()
        confusion[(case["expected_status"], predicted)] += 1
        action = case.get("action", "unrecorded")
        if action not in ("none", "recapture", "retry", "unrecorded"):
            raise ValueError("Invalid operational action.")
        actions[action] += 1
        for code, counts in defects.items():
            if localized:
                a = Counter({k: v for k, v in expected_locations.items() if k[0] == code})
                b = Counter({k: v for k, v in found_locations.items() if k[0] == code})
                counts.update(tp=sum((a & b).values()), fp=sum((b - a).values()), fn=sum((a - b).values()))
            else:
                a, b = truth[code], found[code]
                counts.update(tp=min(a, b), fp=max(0, b-a), fn=max(0, a-b))
        for field in ("devices_expected", "devices_detected", "ferrules_expected", "ferrules_detected",
                      "ocr_total", "ocr_correct", "abby_calls"):
            if field in case:
                value = case[field]
                if type(value) is not int or value < 0:
                    raise ValueError("Measurement counts must be nonnegative integers.")
                totals[field] += value
                measured[field] += 1
        for field in latency:
            if field in case:
                value = case[field]
                if isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(value) or value < 0:
                    raise ValueError("Latency must be nonnegative.")
                latency[field].append(value)
    n = len(cases)
    actual_fail = sum(v for (t, _), v in confusion.items() if t == "FAIL")
    actual_pass = n - actual_fail
    return {
        "cases": n, "status_confusion": {f"{a}->{b}": v for (a, b), v in sorted(confusion.items())},
        "false_match_rate": ratio(confusion[("FAIL", "PASS")], actual_fail),
        "false_defect_rate": ratio(confusion[("PASS", "FAIL")], actual_pass),
        "incomplete_rate": ratio(sum(v for (_, p), v in confusion.items() if p in ("INCOMPLETE", "REVIEW")), n),
        "failure_rate": ratio(sum(v for (_, p), v in confusion.items() if p == "ERROR"), n),
        "defect_matching": "device_row_slots" if localized else "case_code_count",
        "defects": {c: {**v, "precision": ratio(v["tp"], v["tp"]+v["fp"]),
                        "recall": ratio(v["tp"], v["tp"]+v["fn"])} for c, v in sorted(defects.items())},
        "actions": dict(actions), "recapture_rate": ratio(actions["recapture"], n) if not actions["unrecorded"] else None,
        "measurement_cases": dict(measured),
        "device_coverage": ratio(totals["devices_detected"], totals["devices_expected"])
            if measured["devices_detected"] == measured["devices_expected"] == n else None,
        "ferrule_coverage": ratio(totals["ferrules_detected"], totals["ferrules_expected"])
            if measured["ferrules_detected"] == measured["ferrules_expected"] == n else None,
        "ocr_accuracy": ratio(totals["ocr_correct"], totals["ocr_total"])
            if measured["ocr_correct"] == measured["ocr_total"] == n else None,
        "abby_calls_per_crop": ratio(totals["abby_calls"], n) if measured["abby_calls"] == n else None,
        "latency_ms": {k: {"samples": len(v), "mean": round(mean(v), 3),
                            "p95": sorted(v)[ceil(.95*len(v))-1] if len(v) >= 20 else None}
                       if v else None for k, v in latency.items()},
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True)
    print(json.dumps(evaluate(parser.parse_args().manifest), indent=2))
