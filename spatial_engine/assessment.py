"""Golden Reference slot model quality assessment.

Status precedence: invalid > needs_review > provisional > verified. A reference is never
approved automatically; auto_approved is always False and approval remains a human action.
"""
from __future__ import annotations

from collections import Counter

from inspection_engine.v2_schemas import PerceptionV2

from .schemas import SpatialEvidence
from .slot_schemas import DeviceSlotModel, ExcludedDevice, ReferenceQuality, SlotIssue, SlotIssueCode as K
from .topology import row_asymmetry, topology_for


def assess_reference(p: PerceptionV2, spatial: SpatialEvidence, devices: list[DeviceSlotModel],
                     excluded: list[ExcludedDevice], issues: list[SlotIssue]) -> ReferenceQuality:
    issues = list(issues)
    frames = {f.device_obs_id: f for f in spatial.frames}

    def add(code, severity, message, **kw):
        issues.append(SlotIssue(code=code, severity=severity, message=message, **kw))

    if p.status.value == "ERROR":
        add(K.REFERENCE_PERCEPTION_ERROR, "invalid", "Reference perception has ERROR status")
    if not devices:
        add(K.NO_ELIGIBLE_DEVICES, "invalid", "No eligible device is available for a slot model")
    if p.image_quality.warnings:
        add(K.POOR_IMAGE_QUALITY, "review", "Image quality warnings: " + ", ".join(p.image_quality.warnings))
    for d in devices:
        key = d.reference_device_key
        if d.device_label_text is None or d.device_label_status != "ok":
            add(K.MISSING_DEVICE_LABEL, "review", "Device identification label is missing or not readable",
                reference_device_key=key)
        if "ambiguous_boundary" in frames[d.reference_device_obs_id].uncertainty_reasons:
            add(K.AMBIGUOUS_DEVICE_BOUNDARY, "review", "Logical device boundary is ambiguous",
                reference_device_key=key)
        if frames[d.reference_device_obs_id].reliability != "reliable":
            add(K.UNRELIABLE_DEVICE_GEOMETRY, "review", "Device geometry requires review",
                reference_device_key=key)
        for r in (d.upper, d.lower):
            if r.row_visibility in ("not_visible", "partial", "uncertain"):
                add(K.INCOMPLETE_ROW_VISIBILITY, "review", f"{r.row} row visibility is {r.row_visibility}",
                    reference_device_key=key, row=r.row)
            if r.row_visibility == "present" and not r.slots:
                add(K.NO_SLOTS_FOR_PRESENT_ROW, "review", f"{r.row} row is present but has no supported slots",
                    reference_device_key=key, row=r.row)
            if r.slot_source == "observed_ferrules":
                add(K.MISSING_GEOMETRY, "provisional", "No verified terminal geometry or administrator definition",
                    reference_device_key=key, row=r.row)
                add(K.UNVERIFIED_SLOT_POSITIONS, "provisional", "Slots are derived from observed ferrule labels",
                    reference_device_key=key, row=r.row, slot_ids=[s.slot_id for s in r.slots])
            if r.slot_source == "none" and r.row_visibility in ("present", "empty"):
                add(K.MISSING_GEOMETRY, "provisional", "No physical terminal definition for this row",
                    reference_device_key=key, row=r.row)
            overlap = [s.slot_id for s in r.slots if "overlapping_region" in s.uncertainty]
            if overlap:
                add(K.OVERLAPPING_SLOT_REGIONS, "review", "Slot regions overlap", reference_device_key=key,
                    row=r.row, slot_ids=overlap)
            amb = [s.slot_id for s in r.slots if "ambiguous_cluster" in s.uncertainty]
            if amb:
                add(K.AMBIGUOUS_SLOT_CLUSTER, "review", "Ferrule clusters partially overlap",
                    reference_device_key=key, row=r.row, slot_ids=amb)
            if r.uncertain_ferrule_obs_ids:
                add(K.UNCERTAIN_FERRULE_OWNERSHIP, "review", "Ferrules near this row have unresolved ownership",
                    reference_device_key=key, row=r.row, obs_ids=list(r.uncertain_ferrule_obs_ids))
            if r.spacing.uniform is False:
                add(K.NONUNIFORM_SPACING, "info", "Terminal spacing is non-uniform", reference_device_key=key,
                    row=r.row)
        if row_asymmetry(len(d.upper.slots), len(d.lower.slots), topology_for(d.device_type)):
            add(K.ROW_COUNT_ASYMMETRY, "info", "Upper and lower rows have different slot counts (allowed)",
                reference_device_key=key)
    total = sum(len(d.slots()) for d in devices)
    if devices and total == 0:
        add(K.NO_SLOTS_FOR_PRESENT_ROW, "review", "Reference has no terminal slots")
    severities = {i.severity for i in issues}
    provisional = any(s.verification_status == "provisional" for d in devices for s in d.slots())
    status = ("invalid" if "invalid" in severities else "needs_review" if "review" in severities else
              "provisional" if provisional or "provisional" in severities else "verified")
    vc = Counter(s.verification_status for d in devices for s in d.slots())
    counts = {"devices": len(devices), "excluded_devices": len(excluded), "slots": total, **dict(sorted(vc.items()))}
    return ReferenceQuality(status=status, issues=issues, counts=counts)
