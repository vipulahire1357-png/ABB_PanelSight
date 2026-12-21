"""Administrator-only visual review of projected missing-object regions."""
from __future__ import annotations

import math

from adaptive_verification.absence import absence_kind

from django.utils import timezone
from hierarchical_comparison import HierarchicalComparisonResult, create_absence_attestation

from .phase4 import project_admin, review_actor


def absence_candidates(report):
    if not isinstance(report, HierarchicalComparisonResult):
        return []
    devices = {d.reference_device_key: d for d in report.devices if d.reference_device_key}
    candidates = {}
    for f in report.findings:
        kind = target = None
        box = f.projected_expected_box_px
        kind = absence_kind(f)
        if kind == "ferrule_position" and len(f.slot_ids) == 1:
            kind, target = "ferrule_slot", f.slot_ids[0]
        elif kind == "device" and f.reference_device_key:
            kind, target = "device", f.reference_device_key
        elif kind == "device_label" and f.reference_device_key:
            kind, target = "device_label", f.reference_device_key
            device = devices.get(target)
            if device and device.expected_box_px and device.observed_box_px and device.label.expected_box_px:
                a, b, label = device.expected_box_px, device.observed_box_px, device.label.expected_box_px
                if a[2] > a[0] and a[3] > a[1]:
                    box = [round(b[0] + (label[0] - a[0]) * (b[2] - b[0]) / (a[2] - a[0])),
                           round(b[1] + (label[1] - a[1]) * (b[3] - b[1]) / (a[3] - a[1])),
                           round(b[0] + (label[2] - a[0]) * (b[2] - b[0]) / (a[2] - a[0])),
                           round(b[1] + (label[3] - a[1]) * (b[3] - b[1]) / (a[3] - a[1]))]
        if kind and target and box and len(box) == 4 and min(box) >= 0 and box[0] < box[2] and box[1] < box[3]:
            candidates[(kind, target)] = {"kind": kind, "target": target, "region": list(box),
                "label": f.code.replace("_", " ").title(), "finding_id": f.finding_id}
    return list(candidates.values())


def seal_review(user, inspection, report, kind, target, region):
    if not project_admin(user, inspection.project) or inspection.project.is_archived:
        raise PermissionError("An active project administrator is required.")
    candidates = {(c["kind"], c["target"]): c for c in absence_candidates(report)}
    candidate = candidates.get((kind, target))
    if not candidate or candidate["region"] != region:
        raise ValueError("The projected region changed. Reload the current comparison.")
    e = report.evidence
    image = inspection.perception.get("image") or {}
    if (not e.inspection_perception_sha256 or not e.slot_model_sha256 or not e.inspection_image_sha256 or
            not e.reference_metadata_digest_verified or region[2] > image.get("original_width", 0) or
            region[3] > image.get("original_height", 0)):
        raise ValueError("The reviewed region or evidence cannot be verified.")
    return create_absence_attestation(kind=kind, target_id=target, inspection_id=str(inspection.id),
        inspection_image_sha256=e.inspection_image_sha256,
        inspection_perception_sha256=e.inspection_perception_sha256,
        reference_id=str(inspection.golden_reference_id),
        reference_version=str(report.identity.golden_reference_version),
        reference_model_sha256=e.slot_model_sha256, region_px=tuple(region),
        verified_by=review_actor(user), verified_at=timezone.now().isoformat())
