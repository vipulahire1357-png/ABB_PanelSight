"""Evaluation of spatial association and slot localization against verified ground truth.

Accuracy is computed only from files declaring verified=true. No score is produced
without ground truth, and no live performance is implied by synthetic fixtures.
Ground truth (one JSON per image, half-open pixel boxes in the orientation-corrected crop):
{
  "image": "crop.png", "verified": true,
  "devices": [{"key": "A", "box": [x0, y0, x1, y1]}],
  "ferrules": [{"box": [...], "parent": "A" | null, "row": "upper" | "lower" | null,
                "physically_ambiguous": false, "slot_id": "REF-D01-U01" | null}]
}
"""
from __future__ import annotations

import math
import statistics
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from inspection_engine.evaluation import match_boxes

from .schemas import ACCEPTED_STATUSES, AssociationStatus as S, SpatialEvidence
from .engine import require_spatial_integrity
from .slot_schemas import SlotLocalizationResult


class _Truth(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class TruthDevice(_Truth):
    key: str = Field(min_length=1)
    box: list[int] = Field(min_length=4, max_length=4)


class TruthFerrule(_Truth):
    box: list[int] = Field(min_length=4, max_length=4)
    parent: str | None = None
    row: Literal["upper", "lower"] | None = None
    physically_ambiguous: bool = False
    slot_id: str | None = None


class SpatialTruth(_Truth):
    image: str
    verified: Literal[True]
    devices: list[TruthDevice] = Field(max_length=128)
    ferrules: list[TruthFerrule] = Field(max_length=1024)

    @model_validator(mode="after")
    def _check(self):
        keys = [d.key for d in self.devices]
        if len(keys) != len(set(keys)):
            raise ValueError("Device keys must be unique")
        for f in self.ferrules:
            if f.parent is not None and f.parent not in keys:
                raise ValueError("Unknown ground-truth parent")
            if f.physically_ambiguous and f.parent is not None:
                raise ValueError("Physically ambiguous ferrules cannot have a verified parent")
        for b in [d.box for d in self.devices] + [f.box for f in self.ferrules]:
            if min(b) < 0 or b[0] >= b[2] or b[1] >= b[3]:
                raise ValueError("Ground-truth boxes must have positive area")
        return self


def _ratio(n, d):
    return round(n / d, 4) if d else None


def evaluate_spatial(pairs: list[tuple[SpatialTruth, SpatialEvidence]], iou_threshold: float = 0.5,
                     localizations: dict[str, SlotLocalizationResult] | None = None) -> dict:
    """Metrics prioritise false acceptance over coverage.

    parent_accuracy_accepted   correct parent among accepted with a verified parent
    parent_accuracy_overall    correct accepted / all ferrules with a verified parent
    row_accuracy_accepted      correct row among accepted with a verified row
    incorrect_acceptance_rate  accepted with a wrong parent / accepted with a verified parent
    false_certainty_rate       accepted among ferrules that truth marks unassigned or ambiguous
    coverage                   accepted / matched ferrules
    ambiguity_rate             ambiguous status / matched ferrules
    localization_error_mean    mean Euclidean (u, v) error of matched ferrules in the truth parent frame
    slot_localization_accuracy confirmed slot equals the verified slot_id
    latency                    measured processing_s of the evaluated evidence
    """
    if not 0 < iou_threshold <= 1:
        raise ValueError("IoU threshold must be in (0, 1]")
    c = dict(matched=0, accepted=0, parent_known=0, parent_known_accepted=0, parent_correct=0, parent_wrong=0,
             row_known_accepted=0, row_correct=0, uncertain_truth=0, uncertain_truth_accepted=0, ambiguous=0,
             slot_known=0, slot_correct=0, slot_confirmed=0, unmatched_truth=0)
    loc_errors, latencies, seen = [], [], set()
    for truth, ev in pairs:
        if not isinstance(truth, SpatialTruth):
            raise TypeError("Evaluation requires verified ground truth")
        ev = require_spatial_integrity(ev)
        if truth.image in seen:
            raise ValueError("Duplicate ground-truth image")
        seen.add(truth.image)
        if ev.source.image_name is not None and ev.source.image_name != truth.image:
            raise ValueError("Ground truth and evidence image names differ")
        if ev.source.image_width is not None and any(
                b[2] > ev.source.image_width or b[3] > ev.source.image_height
                for b in [d.box for d in truth.devices] + [f.box for f in truth.ferrules]):
            raise ValueError("Ground-truth boxes exceed image dimensions")
        if ev.metrics.processing_s is not None:
            latencies.append(ev.metrics.processing_s)
        frames = [f for f in ev.frames if f.box_px]
        dm = match_boxes([d.box for d in truth.devices], [f.box_px for f in frames], iou_threshold)
        dev_map = {truth.devices[g].key: frames[pi].device_obs_id for g, pi, _ in dm}
        assoc = [a for a in ev.associations if a.ferrule_box_px]
        fm = match_boxes([f.box for f in truth.ferrules], [a.ferrule_box_px for a in assoc], iou_threshold)
        by_truth = {g: assoc[pi] for g, pi, _ in fm}
        loc = (localizations or {}).get(truth.image)
        if loc and loc.inspection_source != ev.source:
            raise ValueError("Slot localizations belong to different inspection evidence")
        loc_by_obs = {x.obs_id: x for x in loc.localizations} if loc else {}
        truth_box = {d.key: d.box for d in truth.devices}
        for gi, tf in enumerate(truth.ferrules):
            c["parent_known"] += tf.parent is not None
            c["uncertain_truth"] += tf.parent is None
            c["slot_known"] += tf.slot_id is not None and loc is not None
            a = by_truth.get(gi)
            if a is None:
                c["unmatched_truth"] += 1
                continue
            c["matched"] += 1
            accepted = a.status in ACCEPTED_STATUSES
            c["accepted"] += accepted
            c["ambiguous"] += a.status == S.AMBIGUOUS
            if tf.parent is None:
                c["uncertain_truth_accepted"] += accepted
            else:
                if accepted:
                    c["parent_known_accepted"] += 1
                    ok = dev_map.get(tf.parent) == a.selected_parent_device_id
                    c["parent_correct"] += ok
                    c["parent_wrong"] += not ok
                    if tf.row is not None:
                        c["row_known_accepted"] += 1
                        c["row_correct"] += tf.row == a.selected_row
                pred_dev = dev_map.get(tf.parent)
                pf = next((f for f in frames if f.device_obs_id == pred_dev), None)
                if pf is not None:
                    tb, pb = truth_box[tf.parent], pf.box_px
                    tu = ((tf.box[0] + tf.box[2]) / 2 - tb[0]) / (tb[2] - tb[0])
                    tv = ((tf.box[1] + tf.box[3]) / 2 - tb[1]) / (tb[3] - tb[1])
                    pu = ((a.ferrule_box_px[0] + a.ferrule_box_px[2]) / 2 - pb[0]) / (pb[2] - pb[0])
                    pv = ((a.ferrule_box_px[1] + a.ferrule_box_px[3]) / 2 - pb[1]) / (pb[3] - pb[1])
                    loc_errors.append(math.hypot(pu - tu, pv - tv))
            if tf.slot_id is not None and loc is not None:
                hit = loc_by_obs.get(a.obs_id)
                if hit is not None and hit.confirmed:
                    c["slot_confirmed"] += 1
                    c["slot_correct"] += hit.selected_slot_id == tf.slot_id
    lat = sorted(latencies)
    return {
        "iou_threshold": iou_threshold,
        "parent_accuracy_accepted": _ratio(c["parent_correct"], c["parent_known_accepted"]),
        "parent_accuracy_overall": _ratio(c["parent_correct"], c["parent_known"]),
        "row_accuracy_accepted": _ratio(c["row_correct"], c["row_known_accepted"]),
        "incorrect_acceptance_rate": _ratio(c["parent_wrong"], c["parent_known_accepted"]),
        "false_certainty_rate": _ratio(c["uncertain_truth_accepted"], c["uncertain_truth"]),
        "coverage": _ratio(c["accepted"], c["matched"]),
        "ambiguity_rate": _ratio(c["ambiguous"], c["matched"]),
        "localization_error_mean": round(statistics.fmean(loc_errors), 6) if loc_errors else None,
        "slot_localization_accuracy": _ratio(c["slot_correct"], c["slot_known"]),
        "slot_confirmation_precision": _ratio(c["slot_correct"], c["slot_confirmed"]),
        "latency_mean_s": round(statistics.fmean(lat), 6) if lat else None,
        "latency_p95_s": lat[min(len(lat) - 1, math.ceil(0.95 * len(lat)) - 1)] if lat else None,
        "counts": c,
    }
