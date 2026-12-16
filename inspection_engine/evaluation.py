"""Lightweight accuracy benchmarking against manually verified ground truth.

Ground-truth file (one JSON per image, pixel boxes [x0,y0,x1,y1] in the
orientation-corrected original image):
{
  "image": "device01.jpg",
  "device": {"name": "VMR", "id": "BAR1", "box": [..], "id_box": [..]} | null,
  "upper": [{"id": "-BAR1-L1", "box": [..]}],
  "lower": [{"id": null, "box": [..]}]
}
Predictions are metadata.json files (panelsight.perception.v1), matched by image name.
Ferrules are matched one-to-one greedily by descending IoU (threshold configurable).
No score is produced without real ground truth.
"""
from __future__ import annotations

import json
import statistics
from pathlib import Path
from typing import Any

from .coordinates import iou
from .schemas import PerceptionResult


def match_boxes(gt: list[list[float]], pred: list[list[float]], threshold: float) -> list[tuple[int, int, float]]:
    """Greedy one-to-one matching by descending IoU. Returns (gt_idx, pred_idx, iou)."""
    pairs = sorted(
        ((iou(g, p), gi, pi) for gi, g in enumerate(gt) for pi, p in enumerate(pred)),
        key=lambda t: (-t[0], t[1], t[2]),
    )
    used_g: set[int] = set()
    used_p: set[int] = set()
    matches = []
    for score, gi, pi in pairs:
        if score < threshold:
            break
        if gi in used_g or pi in used_p:
            continue
        used_g.add(gi)
        used_p.add(pi)
        matches.append((gi, pi, score))
    return matches


def _ratio(num: int, den: int) -> float | None:
    return round(num / den, 4) if den else None


def edit_distance(a: str, b: str) -> int:
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i]
        for j, cb in enumerate(b, 1):
            current.append(min(current[-1] + 1, previous[j] + 1, previous[j - 1] + (ca != cb)))
        previous = current
    return previous[-1]


def evaluate(pairs: list[tuple[dict[str, Any], PerceptionResult]], iou_threshold: float = 0.5) -> dict[str, Any]:
    if not 0 < iou_threshold <= 1:
        raise ValueError("IoU threshold must be in (0, 1].")
    dev_correct = dev_total = id_correct = id_total = 0
    tp = fp = fn = ocr_correct = ocr_total = row_correct = 0
    ious: list[float] = []
    unresolved = total_obs = 0
    latencies: list[float] = []
    api_calls: list[int] = []
    id_localized = id_boxes = readable_total = exact_total = char_errors = char_total = 0
    unreadable_total = unreadable_correct = confident_wrong = confident_total = 0
    count_correct = complete_correct = duplicate_pairs = unassigned = order_ok = order_total = 0
    for gt, pred in pairs:
        gdev = gt.get("device")
        dev_total += 1
        if gdev is None:
            dev_correct += int(pred.device is None or pred.device.box_px is None)
        elif pred.device is not None and pred.device.box_px is not None and iou(gdev["box"], pred.device.box_px) >= iou_threshold:
            dev_correct += 1
        if gdev is not None and gdev.get("id") is not None:
            id_total += 1
            id_correct += int(pred.device_id is not None and pred.device_id.text == gdev["id"])
        if gdev and gdev.get("id_box"):
            id_boxes += 1
            id_localized += int(bool(pred.device_id and pred.device_id.box_px and
                                     iou(gdev["id_box"], pred.device_id.box_px) >= iou_threshold))

        gfer = [(o, "upper") for o in gt.get("upper", [])] + [(o, "lower") for o in gt.get("lower", [])]
        pfer = [o for o in pred.ferrules() if o.box_px is not None]
        matches = match_boxes([g["box"] for g, _ in gfer], [p.box_px for p in pfer], iou_threshold)
        by_gt = {gi: pfer[pi] for gi, pi, _ in matches}
        count_correct += int(len(gfer) == len(pred.ferrules()))
        unassigned += len(pred.unassigned)
        duplicate_pairs += sum(iou(a.box_px, b.box_px) >= 0.5 for i, a in enumerate(pfer) for b in pfer[i + 1:])
        whole = len(matches) == len(gfer) == len(pred.ferrules()) and not pred.unassigned
        for gi, (g, row) in enumerate(gfer):
            p = by_gt.get(gi)
            truth = g.get("id")
            text = p.text if p and p.text is not None else ""
            if truth is None:
                unreadable_total += 1
                unreadable_correct += int(bool(p and p.status in ("unreadable", "occluded", "ambiguous")))
            else:
                readable_total += 1
                exact_total += int(text == truth)
                char_errors += edit_distance(truth, text)
                char_total += len(truth)
            if p and p.status == "ok" and p.text:
                confident_total += 1
                confident_wrong += int(p.text != truth)
            whole = whole and bool(p and p.row == row and p.text == truth)
        complete_correct += int(whole and bool(gdev is None or (pred.device and pred.device_id and
                               pred.device.name == gdev.get("name") and pred.device_id.text == gdev.get("id"))))
        for row in ("upper", "lower"):
            indices = sorted((i for i, (_, r) in enumerate(gfer) if r == row), key=lambda i: gfer[i][0]["box"][0])
            for a, b in zip(indices, indices[1:]):
                if a in by_gt and b in by_gt and by_gt[a].row == row and by_gt[b].row == row:
                    order_total += 1
                    order_ok += int(by_gt[a].box_px[0] < by_gt[b].box_px[0])
        tp += len(matches)
        fp += len(pfer) - len(matches) + sum(1 for o in pred.ferrules() if o.box_px is None)
        fn += len(gfer) - len(matches)
        for gi, pi, score in matches:
            ious.append(score)
            g, grow = gfer[gi]
            p = pfer[pi]
            row_correct += int(p.row == grow)
            if g.get("id") is not None:
                ocr_total += 1
                ocr_correct += int(p.text == g["id"])
        obs = pred.observations()
        total_obs += len(obs)
        unresolved += sum(1 for o in obs if o.needs_review)
        if pred.metrics.total_s is not None:
            latencies.append(pred.metrics.total_s)
        api_calls.append(pred.metrics.api_requests)
    return {
        "images": len(pairs),
        "iou_threshold": iou_threshold,
        "device_detection_accuracy": _ratio(dev_correct, dev_total),
        "device_id_exact_match": _ratio(id_correct, id_total),
        "ferrule_precision": _ratio(tp, tp + fp),
        "ferrule_recall": _ratio(tp, tp + fn),
        "ferrule_f1": _ratio(2 * tp, 2 * tp + fp + fn),
        "ferrule_ocr_exact_match": _ratio(ocr_correct, ocr_total),
        "mean_box_iou": round(statistics.mean(ious), 4) if ious else None,
        "row_assignment_accuracy": _ratio(row_correct, tp),
        "device_id_localization_accuracy": _ratio(id_localized, id_boxes),
        "ferrule_ocr_exact_all_readable": _ratio(exact_total, readable_total),
        "character_error_rate": _ratio(char_errors, char_total),
        "unreadable_detection_accuracy": _ratio(unreadable_correct, unreadable_total),
        "incorrect_confident_ocr_rate": _ratio(confident_wrong, confident_total),
        "ferrule_count_accuracy": _ratio(count_correct, dev_total),
        "adjacent_order_accuracy": _ratio(order_ok, order_total),
        "complete_extraction_accuracy": _ratio(complete_correct, dev_total),
        "duplicate_detection_pairs": duplicate_pairs,
        "unassigned_observations": unassigned,
        "unresolved_observation_rate": _ratio(unresolved, total_obs),
        "average_latency_s": round(statistics.mean(latencies), 4) if latencies else None,
        "average_api_calls_per_image": round(statistics.mean(api_calls), 3) if api_calls else None,
        "counts": {"tp": tp, "fp": fp, "fn": fn, "ocr_evaluated": ocr_total, "id_evaluated": id_total,
                   "readable_ground_truth": readable_total, "characters": char_total,
                   "unreadable_ground_truth": unreadable_total, "confident_predictions": confident_total,
                   "device_id_boxes": id_boxes, "adjacent_pairs": order_total},
    }


def load_pairs(ground_truth_dir: Path, predictions_dir: Path) -> tuple[list[tuple[dict, PerceptionResult]], list[str]]:
    preds: dict[str, PerceptionResult] = {}
    for path in sorted(predictions_dir.rglob("metadata.json")):
        res = PerceptionResult.model_validate(json.loads(path.read_text(encoding="utf-8")))
        if res.image is not None:
            preds.setdefault(res.image.name, res)
    pairs, missing = [], []
    for path in sorted(ground_truth_dir.glob("*.json")):
        gt = json.loads(path.read_text(encoding="utf-8"))
        name = gt.get("image")
        if name in preds:
            pairs.append((gt, preds[name]))
        else:
            missing.append(str(name))
    return pairs, missing
