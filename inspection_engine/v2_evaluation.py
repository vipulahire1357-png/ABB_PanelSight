"""Evaluate hierarchical results against manually verified pixel annotations."""
from __future__ import annotations

import json
import statistics
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .evaluation import match_boxes
from .v2_schemas import PerceptionV2


class GroundTruthModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class TruthLabel(GroundTruthModel):
    text: str | None = None


class TruthDevice(GroundTruthModel):
    key: str = Field(min_length=1)
    box: list[int] = Field(min_length=4, max_length=4)
    label: TruthLabel | None = None


class TruthFerrule(GroundTruthModel):
    box: list[int] = Field(min_length=4, max_length=4)
    text: str | None = None
    parent: str | None = None
    row: Literal["upper", "lower", "unassigned"]


class VerifiedTruth(GroundTruthModel):
    """Boxes are half-open [x0,y0,x1,y1] in the orientation-corrected image."""
    image: str
    verified: Literal[True]
    devices: list[TruthDevice]
    ferrules: list[TruthFerrule]

    @model_validator(mode="after")
    def check_references(self):
        keys = [d.key for d in self.devices]
        if len(keys) != len(set(keys)):
            raise ValueError("Ground-truth device keys must be unique")
        for f in self.ferrules:
            if f.parent is not None and f.parent not in keys:
                raise ValueError("Ground-truth ferrule parent is unknown")
        for box in [d.box for d in self.devices] + [f.box for f in self.ferrules]:
            if min(box) < 0 or box[0] >= box[2] or box[1] >= box[3]:
                raise ValueError("Ground-truth boxes must have positive area")
        return self


def ratio(n, d):
    return round(n / d, 4) if d else None


def operational_metrics(predictions: list[PerceptionV2]) -> dict:
    observations = [o for p in predictions for o in p.observations()]
    calls = [p.metrics.api_requests for p in predictions]
    latencies = [p.metrics.primary_api_s for p in predictions if p.metrics.primary_api_s is not None]
    result = {
        "images": len(predictions),
        "errors": sum(p.status.value == "ERROR" for p in predictions),
        "average_api_requests_per_image": round(statistics.mean(calls), 4) if calls else None,
        "average_primary_latency_s": round(statistics.mean(latencies), 4) if latencies else None,
        "unresolved_observation_rate": ratio(sum(o.needs_review for o in observations), len(observations)),
        "observation_count": len(observations),
    }
    for field in ("input_tokens", "output_tokens", "cached_tokens", "reasoning_tokens", "total_tokens"):
        values = [getattr(p.metrics, field) for p in predictions if getattr(p.metrics, field) is not None]
        result[field] = sum(values) if values else None
        result[field + "_images_reported"] = len(values)
    return result


def evaluate_v2(pairs: list[tuple[VerifiedTruth, PerceptionV2]], threshold: float = .5) -> dict:
    if not 0 < threshold <= 1:
        raise ValueError("IoU threshold must be in (0, 1]")
    dtp = dfp = dfn = ftp = ffp = ffn = count_ok = 0
    label_ok = label_total = ferrule_ok = ferrule_total = assoc_ok = assoc_total = row_ok = row_total = 0
    device_ious = []
    for truth, pred in pairs:
        if not isinstance(truth, VerifiedTruth):
            raise TypeError("Evaluation requires verified ground truth")
        if pred.image and truth.image != pred.image.name:
            raise ValueError("Ground truth and prediction image names differ")
        if pred.image:
            w, h = pred.image.original_width, pred.image.original_height
            if any(b[2] > w or b[3] > h for b in [d.box for d in truth.devices] + [f.box for f in truth.ferrules]):
                raise ValueError("Ground-truth boxes exceed image dimensions")
        devices = pred.devices
        valid_devices = [d for d in devices if d.device.box_px]
        dm = match_boxes([d.box for d in truth.devices], [d.device.box_px for d in valid_devices], threshold)
        by_truth = {gi: valid_devices[pi] for gi, pi, _ in dm}
        parent_map = {truth.devices[gi].key: valid_devices[pi].obs_id for gi, pi, _ in dm}
        dtp += len(dm)
        dfp += len(devices) - len(dm)
        dfn += len(truth.devices) - len(dm)
        device_ious.extend(score for _, _, score in dm)
        count_ok += int(pred.status.value != "ERROR" and len(devices) == len(truth.devices))
        for i, d in enumerate(truth.devices):
            if d.label and d.label.text is not None:
                label_total += 1
                label_ok += int(i in by_truth and by_truth[i].device_id.status == "ok" and
                                by_truth[i].device_id.association == "provider_observed" and
                                by_truth[i].device_id.text == d.label.text)

        ferrules = [o for o in pred.observations() if o.kind == "ferrule"]
        valid_ferrules = [o for o in ferrules if o.box_px]
        fm = match_boxes([f.box for f in truth.ferrules], [o.box_px for o in valid_ferrules], threshold)
        by_ferrule = {gi: valid_ferrules[pi] for gi, pi, _ in fm}
        ftp += len(fm)
        ffp += len(ferrules) - len(fm)
        ffn += len(truth.ferrules) - len(fm)
        for i, f in enumerate(truth.ferrules):
            o = by_ferrule.get(i)
            if f.text is not None:
                ferrule_total += 1
                ferrule_ok += int(o is not None and o.status == "ok" and o.text == f.text)
            if f.parent is not None:
                assoc_total += 1
                assoc_ok += int(o is not None and o.association == "provider_observed" and
                                parent_map.get(f.parent) is not None and o.parent_device_id == parent_map[f.parent])
            if f.row != "unassigned":
                row_total += 1
                row_ok += int(o is not None and o.row == f.row)
    return {
        "iou_threshold": threshold,
        "device_precision": ratio(dtp, dtp + dfp), "device_recall": ratio(dtp, dtp + dfn),
        "device_count_accuracy": ratio(count_ok, len(pairs)),
        "mean_matched_device_iou": round(statistics.mean(device_ious), 4) if device_ious else None,
        "device_label_exact_match": ratio(label_ok, label_total),
        "ferrule_precision": ratio(ftp, ftp + ffp), "ferrule_recall": ratio(ftp, ftp + ffn),
        "ferrule_ocr_exact_match": ratio(ferrule_ok, ferrule_total),
        "preliminary_association_accuracy": ratio(assoc_ok, assoc_total),
        "row_assignment_accuracy": ratio(row_ok, row_total),
        "counts": {"device_tp": dtp, "device_fp": dfp, "device_fn": dfn, "ferrule_tp": ftp,
                   "ferrule_fp": ffp, "ferrule_fn": ffn, "readable_device_labels": label_total,
                   "readable_ferrules": ferrule_total, "known_parents": assoc_total, "known_rows": row_total},
    }


def json_files(path: Path, pattern: str) -> list[Path]:
    if path.is_file():
        return [path]
    if path.is_dir():
        return sorted(path.rglob(pattern))
    raise ValueError(f"Path not found: {path}")


def load_predictions(path: Path) -> list[PerceptionV2]:
    return [PerceptionV2.model_validate_json(p.read_text(encoding="utf-8"))
            for p in json_files(path, "metadata.json")]


def load_truth_pairs(path: Path, predictions: list[PerceptionV2]) -> tuple[list, list[str]]:
    by_name = {}
    for p in predictions:
        if p.image:
            if p.image.name in by_name:
                raise ValueError(f"Duplicate prediction image name: {p.image.name}")
            by_name[p.image.name] = p
    seen = set()
    pairs, missing = [], []
    for file in json_files(path, "*.json"):
        truth = VerifiedTruth.model_validate(json.loads(file.read_text(encoding="utf-8")))
        if truth.image in seen:
            raise ValueError(f"Duplicate ground-truth image name: {truth.image}")
        seen.add(truth.image)
        if truth.image in by_name:
            pairs.append((truth, by_name[truth.image]))
        else:
            missing.append(truth.image)
    return pairs, missing
