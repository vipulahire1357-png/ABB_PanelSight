"""Modules C, E, F, G and H - label comparison, hierarchical slot matching, defect
classification, evidence-based absence decisions and deterministic verdicts.

Order of reasoning, per matched logical device:
  physical correspondence (geometry) -> slot localization (Phase 2 localize_ferrule)
  -> OCR identity comparison inside each slot -> cross-slot classification
  (swap / relocation / wrong ID) -> absence and surplus decisions -> verdicts.
OCR never establishes which slot or device a ferrule belongs to.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Iterable

from inspection_engine.coordinates import iou
from inspection_engine.issue_policy import is_technical, redundant_ferrule_observations
from inspection_engine.quality_policy import recapture_reason
from inspection_engine.v2_labels import label_assessment
from inspection_engine.v2_schemas import IssueCode
from spatial_engine.geometry import DeviceFrame, center
from spatial_engine.schemas import ACCEPTED_STATUSES, Reason
from spatial_engine.slot_localization import localize_ferrule

from .alignment import Similarity
from .correspondence import Pairing
from .findings import FindingRegistry
from .schemas import (
    DeviceComparison, DeviceCorrespondence, ExpectedFerrule, LabelComparison, ObservedFerrule, RowComparison,
    SlotComparison, UnmatchedObservation, Verdict,
)
from .text import compare as compare_text, normalize

BLOCKING_ISSUES = {"INVALID_BOX", "MISSING_BOX", "MALFORMED_OBSERVATION", "MISSING_FIELD", "INVALID_FIELD",
                   "RESPONSE_TRUNCATED", "LIMIT_EXCEEDED", "DEVICE_NOT_DETECTED"}
SUPPORTED = {"terminal_block", "mcb", "fuse"}
PASS_SLOT = {"MATCH", "EMPTY_AS_EXPECTED"}
RESOLVABLE_ASSOCIATION_REASONS = {
    Reason.BOUNDARY_ZONE, Reason.DEVICE_MARGIN_TOO_SMALL, Reason.OVERLAPPING_DEVICE_REGIONS,
    Reason.ROW_MARGIN_TOO_SMALL, Reason.PHASE1_UNCERTAIN_ASSOCIATION, Reason.BEST_DEVICE_NOT_ELIGIBLE,
    Reason.UNCERTAIN_DEVICE_VISIBILITY, Reason.ROW_VISIBILITY_UNCERTAIN,
}


def ibox(box) -> list[int] | None:
    if box is None:
        return None
    x0, y0, x1, y1 = (float(v) for v in box)
    out = [int(math.floor(x0)), int(math.floor(y0)), int(math.ceil(x1)), int(math.ceil(y1))]
    return out if out[0] < out[2] and out[1] < out[3] else None


def coverage(region, target) -> float:
    """Fraction of target covered by region."""
    if not region or not target:
        return 0.0
    ix0, iy0, ix1, iy1 = max(region[0], target[0]), max(region[1], target[1]), min(region[2], target[2]), min(region[3], target[3])
    inter = max(0.0, ix1 - ix0) * max(0.0, iy1 - iy0)
    area = max(0.0, target[2] - target[0]) * max(0.0, target[3] - target[1])
    return inter / area if area > 0 else 0.0


def inside(box, width, height) -> bool:
    return bool(box) and box[0] >= 0 and box[1] >= 0 and box[2] <= width and box[3] <= height


@dataclass
class Obs:
    obs_id: str
    text: str | None
    status: str
    source: str
    human: bool
    reliable: bool
    conflict: bool
    box: list[int] | None
    association: str
    localization: str = "not_localized"
    placement: str = "none"
    slot_id: str | None = None
    finding_ids: list[str] = field(default_factory=list)
    matched: str | None = None
    duplicate_flag: bool = False


@dataclass
class Exp:
    obs_id: str
    text: str | None
    status: str
    reliable: bool
    box: list[int] | None
    outcome: str = "not_compared"
    matched: str | None = None


@dataclass
class SlotWork:
    slot: object
    ref_key: str
    ref_obs_id: str
    insp_obs_id: str
    row: str
    verified: bool
    expected: list[Exp]
    observed: list[Obs] = field(default_factory=list)
    exp_left: list[Exp] = field(default_factory=list)
    obs_left: list[Obs] = field(default_factory=list)
    unreadable: list[Obs] = field(default_factory=list)
    blocked: list[str] = field(default_factory=list)
    projected: list[int] | None = None
    expected_box: list[int] | None = None
    projected_inside: bool = False
    status: str | None = None
    finding_ids: list[str] = field(default_factory=list)
    relocated_in: list[str] = field(default_factory=list)


class Comparator:
    def __init__(self, ev, cfg, sim: Similarity | None, alignment, pairings: list[Pairing]) -> None:
        self.ev, self.cfg, self.sim, self.alignment, self.pairings = ev, cfg, sim, alignment, pairings
        self.f = FindingRegistry()
        ref, insp = ev.reference, ev.inspection
        self.ref_devices = {d.obs_id: d for d in [*ref.perception.devices, *ref.perception.partial_devices]}
        self.ref_partial = {d.obs_id for d in ref.perception.partial_devices}
        self.insp_devices = {d.obs_id: d for d in [*insp.perception.devices, *insp.perception.partial_devices]}
        self.insp_partial = {d.obs_id for d in insp.perception.partial_devices}
        self.ref_obs = {o.obs_id: o for o in ref.perception.observations()}
        self.insp_obs = {o.obs_id: o for o in insp.perception.observations()}
        self.redundant = redundant_ferrule_observations(self.insp_obs.values())
        self.insp_frames = {f.device_obs_id: f for f in insp.spatial.frames}
        self.ref_frames = {f.device_obs_id: f for f in ref.spatial.frames}
        self.assoc = {a.obs_id: a for a in insp.spatial.associations}
        self.model_by_obs = {d.reference_device_obs_id: d for d in ev.slot_model.devices}
        self.decisions = {d.obs_id: d for d in insp.verification.decisions} if insp.verification else {}
        self.ref_decisions = {d.obs_id: d for d in ref.verification.decisions} if ref.verification else {}
        codes = {i.code.value for i in insp.perception.issues}
        self.insp_complete = not (codes & BLOCKING_ISSUES) and not any(
            set(c.value for c in o.issues) & BLOCKING_ISSUES for o in insp.perception.observations())
        self.images_verified = ref.image.sha256 is not None and insp.image.sha256 is not None and ev.reference_digest_verified
        self.width, self.height = insp.image.width, insp.image.height
        self.ref_width, self.ref_height = ref.image.width, ref.image.height
        self.ref_quality = self._effective_reference_quality()
        self.slot_works: list[SlotWork] = []
        self.device_findings: dict[str, list[str]] = {}
        self.unmatched_obs: list[UnmatchedObservation] = []
        self.label_results: dict[str, LabelComparison] = {}
        self._wrong_label_pending = []

    # ------------------------------------------------------------------ helpers
    def _effective_reference_quality(self) -> tuple[str, list[str]]:
        """Phase 2 quality, except that a confirmed-absent reference label is a valid expected state
        (a device without a yellow identification label remains part of the comparison)."""
        model = self.ev.slot_model
        by_key = {d.reference_device_key: d for d in model.devices}
        kept = []
        for issue in model.quality.issues:
            if issue.code.value == "MISSING_DEVICE_LABEL" and issue.reference_device_key in by_key:
                dev = self.ref_devices[by_key[issue.reference_device_key].reference_device_obs_id]
                if label_assessment(dev, partial=dev.obs_id in self.ref_partial) == "missing":
                    continue
            kept.append(issue)
        severities = {i.severity for i in kept}
        provisional = any(s.verification_status == "provisional" for d in model.devices for s in d.slots())
        status = ("invalid" if "invalid" in severities else "needs_review" if "review" in severities else
                  "provisional" if provisional or "provisional" in severities else "verified")
        return status, sorted({i.code.value for i in kept if i.severity in ("review", "invalid")})

    def _dev_key(self, p: Pairing) -> str:
        return (p.ref.obs_id if p.ref else "") + "|" + (p.insp.obs_id if p.insp else "")

    def _attach(self, p: Pairing, fid: str) -> str:
        self.device_findings.setdefault(self._dev_key(p), []).append(fid)
        return fid

    def _inconclusive(self, reason: str, message: str, **fields) -> str:
        """Record a failed required comparison independently of technical diagnostics."""
        return self.f.add("COMPARISON_INCONCLUSIVE", reason, message, evidence="uncertain", **fields)

    def _required_device_inconclusive(self, p, fids):
        if not p.ref or self.comparable(p) or any(self.f.category(i) in ("defect", "error", "incomplete") for i in fids):
            return
        technical = next((self.f.get(i) for i in fids if self.f.get(i).code == "SUSPECTED_MISSING_DEVICE"), None)
        proj = self._projected_device(p) if p.ref.has_box and self.alignment and self.alignment.reliable else None
        reason = "required_device_not_observed" if not p.insp else "required_device_correspondence_unresolved"
        fid = self._inconclusive(reason, "The expected device could not be reliably matched. Recapture or reprocess the crop.",
                                 row="device", **self._ids(p), expected_box_px=ibox(p.ref.box),
                                 projected_expected_box_px=ibox(proj),
                                 supporting_evidence=technical.supporting_evidence if technical else {})
        self._attach(p, fid)

    def _ids(self, p: Pairing | None) -> dict:
        if p is None:
            return {}
        model = self.model_by_obs.get(p.ref.obs_id) if p.ref else None
        return {"reference_device_obs_id": p.ref.obs_id if p.ref else None,
                "reference_device_key": model.reference_device_key if model else None,
                "inspection_device_obs_id": p.insp.obs_id if p.insp else None}

    def verified_ocr(self, obs_id, text):
        """A second, bound reading must agree with the primary text."""
        d = self.decisions.get(obs_id)
        return bool(d and not d.review_required and d.finding and d.finding.ocr_status == "ok"
                    and normalize(d.finding.text) == normalize(text) and normalize(text)
                    and any(t.task in ("ferrule_ocr", "device_label") and
                            t.outcome in ("confirmed", "resolved") and not t.review_required for t in d.tasks))

    def effective(self, obs_id: str) -> Obs:
        o = self.insp_obs[obs_id]
        human = obs_id in self.ev.inspection.corrected_obs_ids
        d = self.decisions.get(obs_id)
        conflict = d is not None and d.outcome == "conflict"
        text, status, source = o.text, o.status, "primary"
        if human:
            source = "human_correction"
        elif d is not None and not conflict and o.status != "ok" and d.finding is not None and not d.review_required:
            ok_task = any(t.task in ("ferrule_ocr", "device_label") and t.outcome in ("confirmed", "resolved") and
                          not t.review_required for t in d.tasks)
            if ok_task and d.finding.ocr_status == "ok" and normalize(d.finding.text):
                text, status, source = d.finding.text, "ok", "adaptive_verification"
        reliable = status == "ok" and bool(normalize(text)) and not conflict
        a = self.assoc.get(obs_id)
        return Obs(obs_id, text, status, source, human, reliable, conflict, list(o.box_px) if o.box_px else None,
                   a.status.value if a else "label", duplicate_flag=IssueCode.DUPLICATE_DETECTION in o.issues)

    def ref_expected(self, obs_id: str) -> Exp:
        o = self.ref_obs[obs_id]
        d = self.ref_decisions.get(obs_id)
        reliable = o.status == "ok" and bool(normalize(o.text)) and not (d is not None and d.outcome == "conflict")
        return Exp(obs_id, o.text, o.status, reliable, list(o.box_px) if o.box_px else None)

    def comparable(self, p: Pairing) -> bool:
        if not (p.status == "matched" and p.reliable and p.ref and p.insp):
            return False
        frame = self.insp_frames.get(p.insp.obs_id)
        return (p.ref.obs_id in self.model_by_obs and frame is not None
                and frame.box_px is not None and (frame.eligibility == "eligible" or self._positive_device_frame(p)))

    def _positive_device_frame(self, p):
        fr = self.insp_frames.get(p.insp.obs_id) if p.insp else None
        dev = self.insp_devices.get(p.insp.obs_id) if p.insp else None
        return bool(fr and fr.box_px and fr.reliability != "unusable" and dev and dev.boundary == "clear" and
                    set(fr.uncertainty_reasons) <= {"partial_visibility", "uncertain_visibility", "device_needs_review", "uncertain_device_type"})

    def orientation_consistent(self, p: Pairing) -> bool:
        if self.sim is None:
            return False
        ref_angle = self.model_by_obs[p.ref.obs_id].frame_angle_deg
        frame = self.insp_frames[p.insp.obs_id]
        insp_angle = frame.transform.angle_deg if frame.transform else 0.0
        global_deg = math.degrees(self.sim.theta)
        return abs((insp_angle - ref_angle) - global_deg) <= self.cfg.ferrules.orientation_tolerance_deg

    # ------------------------------------------------------------------ run
    def run(self):
        if reason := recapture_reason(self.ev.inspection.perception.image_quality):
            self._inconclusive("image_recapture_required", reason)
            return [], [], [], self.f.sorted()
        self._global_findings()
        if not self.pairings:
            self._inconclusive("no_reference_devices", "No required reference devices could be compared.")
        for p in self.pairings:
            self._device_level(p)
        for p in self.pairings:
            if self.comparable(p):
                self._label(p)
            elif p.ref and p.insp:
                self.label_results[self._dev_key(p)] = LabelComparison(status="NOT_COMPARED", verdict=Verdict.INCOMPLETE)
        self._label_cross_device()
        for p in self.pairings:
            if self.comparable(p):
                self._localize_device(p)
        self._ferrules_outside_comparable()
        self._classify_slots()
        return self._assemble()

    # ------------------------------------------------------------------ global
    def _global_findings(self) -> None:
        ev = self.ev
        self._check_identity_evidence()
        for code, message in ev.notes:
            self.f.add("EVIDENCE_NOT_VERIFIED", "evidence_identity_not_recomputed", message, evidence="uncertain")
        q, blocking = self.ref_quality
        if q not in ("verified", "provisional"):
            self.f.add("REFERENCE_INCOMPLETE", f"slot_model_quality_{q}",
                       f"Golden Reference terminal slot model quality is {q}.", evidence="uncertain",
                       supporting_evidence={"blocking_issues": blocking, "phase2_status": ev.slot_model.quality.status})
        if not self.insp_complete:
            self.f.add("INCOMPLETE_INSPECTION_COVERAGE", "perception_blocking_issues",
                       "Inspection perception reports incomplete or malformed extraction.", evidence="uncertain",
                       supporting_evidence={"issues": sorted({i.code.value for i in ev.inspection.perception.issues})})
        lost = sorted({i.code.value for i in ev.inspection.perception.issues} &
                      {"RESPONSE_TRUNCATED", "LIMIT_EXCEEDED", "MALFORMED_OBSERVATION"})
        if lost:
            self._inconclusive("extraction_lost_observations",
                               "Inspection extraction may omit devices or ferrules. Recapture or reprocess the crop.",
                               supporting_evidence={"extraction_issues": lost})
        if ev.inspection.perception.image_quality.warnings:
            self.f.add("IMAGE_QUALITY_WARNING", "provisional_quality_thresholds", "Inspection image quality warnings.",
                       evidence="uncertain",
                       supporting_evidence={"warnings": list(ev.inspection.perception.image_quality.warnings)})
        if self.alignment and not self.alignment.reliable and self.alignment.reference_devices and \
                self.alignment.inspection_devices:
            self.f.add("UNRELIABLE_ALIGNMENT", (self.alignment.reasons or ["alignment_unreliable"])[0],
                       "Reference-to-inspection device alignment is not reliable; correspondences are not confirmed.",
                       evidence="uncertain", supporting_evidence=self.alignment.model_dump(mode="json"))

    def _check_identity_evidence(self):
        if not self.images_verified:
            self.f.add("INTEGRITY_FAILURE", "identity_evidence_unverifiable",
                       "Provide the original reference metadata and both canonical image files to verify their hashes.",
                       evidence="integrity")

    # ------------------------------------------------------------------ devices
    def _device_level(self, p: Pairing) -> None:
        ids = self._ids(p)
        if p.ref and p.ref.obs_id not in self.model_by_obs:
            self._attach(p, self.f.add("REFERENCE_INCOMPLETE", "reference_device_not_modelled",
                                       "Reference device is excluded from the terminal slot model.", evidence="uncertain",
                                       row="device", **ids))
        if p.status == "ambiguous":
            self._attach(p, self.f.add("AMBIGUOUS_DEVICE_MAPPING", p.reasons[0] if p.reasons else "ambiguous",
                                       "Device correspondence is not reliable and is not used for defects.",
                                       evidence="uncertain", row="device", **ids,
                                       supporting_evidence={"cost": p.cost.model_dump() if p.cost else None,
                                                            "margin": p.margin, "reasons": p.reasons}))
            return
        if p.status == "matched":
            frame = self.insp_frames.get(p.insp.obs_id)
            if p.ref.device_type != p.insp.device_type:
                rd, observed = self.ref_devices[p.ref.obs_id], self.insp_devices[p.insp.obs_id]
                known = (p.ref.device_type in SUPPORTED and p.insp.device_type in SUPPORTED
                         and p.reliable and p.ref.reliable and p.insp.reliable and frame
                         and frame.reliability == "reliable" and rd.boundary == observed.boundary == "clear"
                         and IssueCode.UNCERTAIN_DEVICE_TYPE not in rd.issues
                         and IssueCode.UNCERTAIN_DEVICE_TYPE not in observed.issues)
                fid = self.f.add("WRONG_DEVICE_TYPE" if known else "AMBIGUOUS_DEVICE_TYPE",
                                 "type_differs_at_corresponding_position",
                                 "Device type differs from the reference." if known else "Device type could not be reliably identified.",
                                 evidence=None if known else "uncertain", row="device", **ids,
                                 expected_value=p.ref.device_type, observed_value=p.insp.device_type,
                                 observed_box_px=ibox(p.insp.box), expected_box_px=ibox(p.ref.box))
                self._attach(p, fid)
                if not known:
                    self._attach(p, self._inconclusive("device_type_unresolved", "Device type could not be reliably identified.",
                                                       row="device", **ids))
            elif p.ref.device_type not in SUPPORTED:
                self._attach(p, self._inconclusive("device_type_unresolved", "Device type could not be reliably identified.",
                                                   row="device", **ids))
            if frame is None or frame.eligibility != "eligible":
                self._attach(p, self.f.add("PARTIAL_VISIBILITY", "inspection_device_not_eligible",
                                           "Inspection device is partially visible; terminals are not compared.",
                                           evidence="uncertain", row="device", **ids, observed_box_px=ibox(p.insp.box),
                                           supporting_evidence={"eligibility_reasons": frame.eligibility_reasons if frame else []}))
            return
        if p.status == "unmatched_reference":
            self._missing_device(p, ids)
        elif p.status == "unmatched_inspection":
            self._extra_device(p, ids)

    def _projected_device(self, p: Pairing) -> list[float] | None:
        return self.sim.box(p.ref.box) if self.sim and p.ref else None

    def _missing_device(self, p: Pairing, ids: dict) -> None:
        if p.ref.obs_id not in self.model_by_obs:
            return  # reported as REFERENCE_INCOMPLETE
        proj = self._projected_device(p) if p.ref.has_box else None
        reasons = []
        if not (self.alignment and self.alignment.reliable and proj):
            reasons.append("alignment_unreliable")
        elif not inside(proj, self.width, self.height):
            fid = self.f.add("INCOMPLETE_INSPECTION_COVERAGE", "expected_device_outside_inspection_crop",
                             "The expected device position is outside the inspection crop.", evidence="uncertain",
                             row="device", **ids, projected_expected_box_px=ibox(proj), expected_box_px=ibox(p.ref.box))
            self._attach(p, fid)
            return
        if proj:
            for d in self.insp_devices.values():
                if d.device.box_px and (coverage(d.device.box_px, proj) > self.cfg.correspondence.region_overlap_conflict):
                    reasons.append("inspection_device_overlaps_expected_region")
                    break
            h = proj[3] - proj[1]
            region = [proj[0], proj[1] - h, proj[2], proj[3] + h]
            for o in self.insp_obs.values():
                if o.box_px:
                    cx, cy = center(o.box_px)
                    if region[0] <= cx <= region[2] and region[1] <= cy <= region[3]:
                        reasons.append("observations_in_expected_region")
                        break
        if not self.insp_complete:
            reasons.append("inspection_coverage_incomplete")
        if not self.images_verified:
            reasons.append("image_identity_unverified")
        key = self.model_by_obs[p.ref.obs_id].reference_device_key
        att = self.ev.attestations.get(("device", key))
        if att is None:
            reasons.append("no_positive_absence_evidence")
        elif proj and coverage(att.region_px, proj) < self.cfg.evidence.attestation_min_coverage:
            reasons.append("attestation_does_not_cover_expected_region")
        evidence = {"failed_conditions": reasons, "attestation_sha256": att.attestation_sha256 if att else None}
        common = dict(row="device", **ids, expected_value=p.ref.device_type, expected_box_px=ibox(p.ref.box),
                      projected_expected_box_px=ibox(proj), supporting_evidence=evidence)
        if not reasons:
            fid = self.f.add("MISSING_DEVICE", "absence_attested", "Expected device is absent at its verified position.", **common)
        elif att is not None and set(reasons) & {"inspection_device_overlaps_expected_region", "observations_in_expected_region"}:
            fid = self.f.add("CONFLICTING_VERIFICATION_EVIDENCE", "attestation_conflicts_with_observations",
                             "Absence attestation conflicts with observations in the expected region.", **common)
        else:
            fid = self.f.add("SUSPECTED_MISSING_DEVICE", reasons[0],
                             "Reference device has no corresponding inspection device; absence is not confirmed.", **common)
        self._attach(p, fid)

    def _inverse_box(self, box) -> list[float] | None:
        s = self.sim
        if s is None:
            return None
        c, si = math.cos(-s.theta), math.sin(-s.theta)
        pts = []
        for x, y in ((box[0], box[1]), (box[2], box[1]), (box[2], box[3]), (box[0], box[3])):
            dx, dy = (x - s.tx) / s.scale, (y - s.ty) / s.scale
            pts.append((c * dx - si * dy, si * dx + c * dy))
        return [min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts)]

    def _extra_device(self, p: Pairing, ids: dict) -> None:
        d = self.insp_devices[p.insp.obs_id]
        frame = self.insp_frames.get(p.insp.obs_id)
        reasons = []
        if not (self.alignment and self.alignment.reliable):
            reasons.append("alignment_unreliable")
        if frame is None or frame.eligibility != "eligible" or frame.reliability != "reliable" or \
                p.insp.device_type not in SUPPORTED or p.insp.obs_id in self.insp_partial or \
                d.boundary != "clear" or IssueCode.UNCERTAIN_DEVICE_TYPE in d.issues:
            reasons.append("inspection_device_not_fully_reliable")
        back = self._inverse_box(p.insp.box) if p.insp.has_box else None
        if not p.insp.has_box:
            reasons.append("device_box_invalid")
        elif back is None or not inside(back, self.ref_width, self.ref_height):
            reasons.append("position_outside_reference_crop")
        else:
            for rd in self.ref_devices.values():
                if rd.device.box_px and coverage(rd.device.box_px, back) > self.cfg.correspondence.region_overlap_conflict:
                    reasons.append("reference_device_overlaps_region")
                    break
        if self.cfg.evidence.require_verified_reference_for_extra_device and self.ref_quality[0] != "verified":
            reasons.append("reference_inventory_not_verified")
        if not self.insp_complete:
            reasons.append("inspection_coverage_incomplete")
        if not self.images_verified:
            reasons.append("image_identity_unverified")
        owned = sorted(a.obs_id for a in self.assoc.values() if a.selected_parent_device_id == p.insp.obs_id)
        common = dict(row="device", **ids, observed_value=p.insp.device_type, observed_box_px=ibox(p.insp.box),
                      observed_obs_ids=[p.insp.obs_id, *owned],
                      supporting_evidence={"failed_conditions": reasons, "reference_region_px": [round(v, 2) for v in back] if back else None})
        if not reasons:
            fid = self.f.add("EXTRA_DEVICE", "no_device_in_verified_reference_region",
                             "Inspection device has no counterpart in the verified Golden Reference.", **common)
        else:
            fid = self.f.add("SUSPECTED_EXTRA_DEVICE", reasons[0],
                             "Inspection device has no reference counterpart; surplus is not confirmed.", **common)
        self._attach(p, fid)
        for oid in owned:
            o = self.effective(oid)
            self.unmatched_obs.append(UnmatchedObservation(obs_id=oid, inspection_device_obs_id=p.insp.obs_id,
                                                           row=self.assoc[oid].selected_row, text=o.text, box_px=o.box,
                                                           reason="parent_device_unmatched", finding_ids=[fid]))

    # ------------------------------------------------------------------ labels (Module C)
    def _label_state(self, p: Pairing) -> tuple[str, Obs | None, list[str]]:
        """Observed label state: readable | missing_confirmed | missing_unconfirmed | occluded |
        unreadable | uncertain_association | conflict."""
        d = self.insp_devices[p.insp.obs_id]
        label = d.device_id
        o = self.effective(label.obs_id)
        frame = self.insp_frames[p.insp.obs_id]
        dec = self.decisions.get(label.obs_id)
        label_geometry = (label.box_valid and label.box_px and d.device.box_px and
                          coverage(d.device.box_px, label.box_px) >= 0.8 and
                          not any(other.obs_id != d.obs_id and other.device.box_px and
                                  coverage(other.device.box_px, label.box_px) >= 0.2
                                  for other in self.insp_devices.values()))
        if label.association != "provider_observed" and not label_geometry:
            return "uncertain_association", o, []
        if o.conflict:
            expected = self.ref_devices[p.ref.obs_id].device_id
            if (o.status == "ok" and label.box_valid and (label_geometry or IssueCode.IMPLAUSIBLE_ASSOCIATION not in label.issues)
                    and expected.status == "ok" and
                    normalize(o.text) and normalize(o.text) == normalize(expected.text)):
                o.reliable = True
                return "readable", o, []
            return "conflict", o, ["verification_conflict"]
        if o.reliable and label.box_valid and (label_geometry or IssueCode.IMPLAUSIBLE_ASSOCIATION not in label.issues):
            return "readable", o, []
        primary_missing = label_assessment(d, partial=p.insp.obs_id in self.insp_partial) == "missing"
        phase3_empty = dec is not None and not dec.review_required and any(
            t.task == "device_label" and t.reason == "visible_expected_area_empty" and t.outcome == "resolved" for t in dec.tasks)
        key = self.model_by_obs[p.ref.obs_id].reference_device_key
        att = self.ev.attestations.get(("device_label", key))
        if primary_missing or phase3_empty or (att is not None and not label.box_valid and o.text is None):
            failed = []
            if frame.reliability != "reliable":
                failed.append("device_geometry_unreliable")
            if not self.insp_complete:
                failed.append("inspection_coverage_incomplete")
            if not self.images_verified:
                failed.append("image_identity_unverified")
            if att is not None and d.device.box_px and coverage(att.region_px, d.device.box_px) <= 0:
                failed.append("attestation_outside_device")
            return ("missing_confirmed" if not failed else "missing_unconfirmed"), o, failed
        if label.status == "occluded" or label.label_visibility == "not_visible" or label.expected_area in ("not_visible", "partial"):
            return "occluded", o, []
        return "unreadable", o, []

    def _label(self, p: Pairing) -> None:
        ids = self._ids(p)
        rdev = self.ref_devices[p.ref.obs_id]
        rl = rdev.device_id
        exp_state = label_assessment(rdev, partial=p.ref.obs_id in self.ref_partial)
        rdec = self.ref_decisions.get(rl.obs_id)
        if exp_state is None and rdec is not None and rdec.outcome == "conflict":
            exp_state = "review"
        exp_text = rl.text if exp_state is None else None
        state, o, failed = self._label_state(p)
        base = dict(expected_text=exp_text, observed_text=o.text if o else None, expected_obs_id=rl.obs_id,
                    observed_obs_id=o.obs_id if o else None, expected_box_px=ibox(rl.box_px),
                    observed_box_px=o.box if o else None, text_source=o.source if o and o.text else "none",
                    human_corrected=bool(o and o.human))
        fcommon = dict(row="label", **ids, expected_value=exp_text, observed_value=o.text if o else None,
                       expected_obs_ids=[rl.obs_id], observed_obs_ids=[o.obs_id] if o else [],
                       expected_box_px=ibox(rl.box_px), observed_box_px=o.box if o else None)
        key = self._dev_key(p)

        def review(code, reason, msg, status, ev="uncertain", extra=None):
            fid = self.f.add(code, reason, msg, evidence=ev, **fcommon, supporting_evidence=extra or {})
            fids = [fid]
            if is_technical(code):
                required_reason = ("required_device_label_not_observed" if code == "SUSPECTED_MISSING_DEVICE_LABEL"
                                   else "required_label_unresolved")
                projected = None
                if required_reason == "required_device_label_not_observed" and rl.box_px and p.ref.has_box and p.insp.has_box:
                    rf = DeviceFrame.from_box(p.ref.box, p.ref.angle_deg)
                    inf = DeviceFrame.from_box(p.insp.box, p.insp.angle_deg)
                    projected = ibox(inf.from_rel_box(rf.to_rel_box(rl.box_px)))
                fids.append(self._inconclusive(required_reason, msg, **fcommon,
                            projected_expected_box_px=projected, supporting_evidence=extra or {}))
            self.label_results[key] = LabelComparison(status=status, verdict=Verdict.INCOMPLETE, finding_ids=fids, **base)

        if exp_state == "review":
            return review("REFERENCE_INCOMPLETE", "reference_label_unreliable",
                          "Golden Reference device label is not reliably readable.", "REFERENCE_UNRELIABLE")
        if state == "uncertain_association":
            return review("UNCERTAIN_LABEL_ASSOCIATION", "label_parent_uncertain",
                          "Observed label is not reliably associated with this device.", "UNCERTAIN_ASSOCIATION")
        if state == "conflict":
            return review("CONFLICTING_VERIFICATION_EVIDENCE", "verification_conflict",
                          "Adaptive verification disagrees with the primary label reading.", "CONFLICTING_EVIDENCE")
        if state == "occluded":
            return review("OCCLUSION", "label_area_not_visible",
                          "Label area is occluded or not visible; absence cannot be confirmed.", "UNREADABLE")
        if state == "unreadable":
            return review("UNREADABLE_DEVICE_LABEL", "label_unreadable",
                          "Device label is present but unreadable.", "UNREADABLE")
        if exp_state == "missing":  # reference verifies that no label is fitted
            if state == "missing_confirmed":
                self.label_results[key] = LabelComparison(status="CORRECT_NO_LABEL", verdict=Verdict.PASS, **base)
                return
            if state == "missing_unconfirmed":
                return review("SUSPECTED_MISSING_DEVICE_LABEL", failed[0], "Label absence is not fully confirmed.",
                              "SUSPECTED_MISSING", extra={"failed_conditions": failed})
            self.label_results[key] = LabelComparison(status="WRONG", verdict=Verdict.FAIL, **base)
            self._wrong_label_pending.append((p, None, o, fcommon))
            return
        if state == "missing_confirmed":
            fid = self.f.add("MISSING_DEVICE_LABEL", "visible_label_area_empty",
                             f"Expected device label {exp_text!r} is missing.", **fcommon,
                             supporting_evidence={"absence_basis": "primary_visible_area_and_verified_geometry"})
            self.label_results[key] = LabelComparison(status="MISSING", verdict=Verdict.FAIL, finding_ids=[fid], **base)
            return
        if state == "missing_unconfirmed":
            return review("SUSPECTED_MISSING_DEVICE_LABEL", failed[0], "Label appears absent but absence is not confirmed.",
                          "SUSPECTED_MISSING", extra={"failed_conditions": failed})
        verdict = compare_text(exp_text, o.text)
        if verdict == "match":
            self.label_results[key] = LabelComparison(status="CORRECT", verdict=Verdict.PASS, **base)
        elif verdict == "confusable" and not self.verified_ocr(o.obs_id, o.text):
            review("OCR_CONFUSABLE", "ocr_confusable_characters",
                   "Observed label differs only by OCR-confusable characters.", "OCR_CONFUSABLE")
        else:
            self.label_results[key] = LabelComparison(status="WRONG", verdict=Verdict.FAIL, **base)
            self._wrong_label_pending.append((p, exp_text, o, fcommon))

    def _label_cross_device(self) -> None:
        pending = self._wrong_label_pending
        exp_count, obs_count = {}, {}
        for p in self.pairings:
            if p.ref and p.ref.obs_id in self.ref_devices:
                t = normalize(self.ref_devices[p.ref.obs_id].device_id.text)
                if t:
                    exp_count[t] = exp_count.get(t, 0) + 1
            if p.insp:
                o = self.effective(self.insp_devices[p.insp.obs_id].device_id.obs_id)
                if o.reliable:
                    obs_count[normalize(o.text)] = obs_count.get(normalize(o.text), 0) + 1
        done = set()
        for idx, (p, exp, o, common) in enumerate(pending):
            if idx in done:
                continue
            partner = None
            for jdx, (q, exp2, o2, _) in enumerate(pending):
                if jdx <= idx or jdx in done or exp is None or exp2 is None:
                    continue
                if normalize(o.text) == normalize(exp2) and normalize(o2.text) == normalize(exp) and \
                        exp_count.get(normalize(exp)) == 1 and exp_count.get(normalize(exp2)) == 1:
                    partner = (jdx, q, exp2, o2)
                    break
            if partner:
                jdx, q, exp2, o2 = partner
                ids, qids = self._ids(p), self._ids(q)
                fid = self.f.add("SWAPPED_DEVICE_LABELS", "reciprocal_label_exchange",
                                 f"Device labels {exp!r} and {exp2!r} are exchanged between corresponding devices.",
                                 row="label", **ids, expected_value=f"{exp} / {exp2}", observed_value=f"{o.text} / {o2.text}",
                                 expected_obs_ids=common["expected_obs_ids"] + [self.ref_devices[q.ref.obs_id].device_id.obs_id],
                                 observed_obs_ids=[o.obs_id, o2.obs_id], observed_box_px=o.box,
                                 supporting_evidence={"devices": [ids, qids], "correspondence_basis": "geometry"})
                for dev, oo in ((p, o), (q, o2)):
                    res = self.label_results[self._dev_key(dev)]
                    self.label_results[self._dev_key(dev)] = res.model_copy(update={"status": "SWAPPED", "finding_ids": [fid]})
                self._attach(q, fid)
                done |= {idx, jdx}
                continue
            dup = obs_count.get(normalize(o.text), 0) > 1
            fid = self.f.add("WRONG_DEVICE_LABEL", "label_differs_from_reference" if exp else "label_present_where_none_expected",
                             f"Expected device label {exp!r}, observed {o.text!r}.", **common,
                             supporting_evidence={"duplicate_observed_label": dup, "correspondence_basis": "geometry"})
            res = self.label_results[self._dev_key(p)]
            self.label_results[self._dev_key(p)] = res.model_copy(update={"finding_ids": [fid]})
            done.add(idx)
        # Duplicate labels among devices that are not reliably compared remain reviewable.
        groups: dict[str, list[Pairing]] = {}
        for p in self.pairings:
            if p.insp:
                o = self.effective(self.insp_devices[p.insp.obs_id].device_id.obs_id)
                if o.reliable:
                    groups.setdefault(normalize(o.text), []).append(p)
        for text, ps in sorted(groups.items()):
            if len(ps) > 1 and exp_count.get(text, 0) < len(ps) and any(not self.comparable(q) for q in ps):
                fid = self.f.add("DUPLICATE_DEVICE_LABEL", "duplicate_label_on_uncompared_device",
                                 f"Label {text!r} appears on {len(ps)} inspection devices.", evidence="uncertain", row="label",
                                 observed_value=text, observed_obs_ids=sorted(q.insp.obs_id for q in ps))
                for q in ps:
                    if not self.comparable(q):
                        self._attach(q, fid)

    # ------------------------------------------------------------------ slots (Modules D, E)
    def _band(self, model_dev, row, slot) -> tuple[float, float]:
        frame = DeviceFrame.from_box(model_dev.box_px, model_dev.frame_angle_deg)
        ids = slot.expected_ferrule_obs_ids or [i for s in getattr(model_dev, row).slots for i in s.expected_ferrule_obs_ids]
        boxes = [self.ref_obs[i].box_px for i in ids if i in self.ref_obs and self.ref_obs[i].box_px]
        if boxes:
            rels = [frame.to_rel_box(b) for b in boxes]
            pad = self.cfg.ferrules.v_band_padding
            return min(r[1] for r in rels) - pad, max(r[3] for r in rels) + pad
        band = self.cfg.ferrules.default_upper_band_v if row == "upper" else self.cfg.ferrules.default_lower_band_v
        return band[0], band[1]

    def _signature_membership(self, association):
        """Resolve only a unique geometric terminal candidate, without using OCR."""
        a = association
        if (not a.ferrule_box_px or a.status.value not in ("ambiguous", "insufficient_evidence")
                or not set(a.reasons) <= RESOLVABLE_ASSOCIATION_REASONS):
            return None
        by_device = {p.insp.obs_id: p for p in self.pairings if p.insp and self.comparable(p)}
        if any(c.passed_gates and c.device_obs_id not in by_device for c in a.candidates):
            return None
        matches = []
        for c in a.candidates:
            if not c.passed_gates or c.device_obs_id not in by_device:
                continue
            p = by_device[c.device_obs_id]
            if not self.orientation_consistent(p):
                continue
            fr = self.insp_frames[p.insp.obs_id]
            frame = DeviceFrame.from_box(fr.box_px, fr.transform.angle_deg if fr.transform else 0.0)
            u, v = frame.to_rel_point(*center(a.ferrule_box_px))
            model = self.model_by_obs[p.ref.obs_id]
            for slot in getattr(model, c.row).slots:
                v0, v1 = self._band(model, c.row, slot)
                if slot.tolerance_u_min <= u <= slot.tolerance_u_max and v0 <= v <= v1:
                    matches.append((p.insp.obs_id, c.row, slot.slot_id))
        return matches[0] if len(matches) == 1 else None

    def _redundant_observation(self, obs_id):
        return (obs_id in self.redundant and not self.effective(obs_id).conflict
                and self.effective(self.redundant[obs_id]).reliable)

    def _localize_device(self, p: Pairing) -> None:
        ids = self._ids(p)
        model_dev = self.model_by_obs[p.ref.obs_id]
        frame = self.insp_frames[p.insp.obs_id]
        angle = frame.transform.angle_deg if frame.transform else 0.0
        insp_frame = DeviceFrame.from_box(frame.box_px, angle)
        ref_frame = DeviceFrame.from_box(model_dev.box_px, model_dev.frame_angle_deg)
        oriented = self.orientation_consistent(p)
        works: dict[str, SlotWork] = {}
        for row in ("upper", "lower"):
            for slot in getattr(model_dev, row).slots:
                verified = (slot.verification_status != "provisional" and not slot.uncertainty and not slot.needs_review
                            and slot.visibility == "visible")
                v0, v1 = self._band(model_dev, row, slot)
                proj = insp_frame.from_rel_box([slot.u_min, v0, slot.u_max, v1])
                exp_box = ref_frame.from_rel_box([slot.u_min, v0, slot.u_max, v1])
                sw = SlotWork(slot, model_dev.reference_device_key, p.ref.obs_id, p.insp.obs_id, row, verified,
                              [self.ref_expected(i) for i in slot.expected_ferrule_obs_ids], projected=ibox(proj),
                              expected_box=ibox(exp_box), projected_inside=inside(proj, self.width, self.height))
                works[slot.slot_id] = sw
                self.slot_works.append(sw)
        for a in sorted(self.assoc.values(), key=lambda a: a.obs_id):
            if self._redundant_observation(a.obs_id):
                continue
            if a.status in ACCEPTED_STATUSES:
                if a.selected_parent_device_id != p.insp.obs_id:
                    continue
                o = self.effective(a.obs_id)
                row = a.selected_row
                slots = getattr(model_dev, row).slots
                loc = localize_ferrule(slots, reference_device_key=model_dev.reference_device_key, row=row,
                                       ferrule_box_px=a.ferrule_box_px, device_box_px=frame.box_px, angle_deg=angle,
                                       association=a, inspection_device_obs_id=p.insp.obs_id,
                                       geometry_reliability="reliable" if self._positive_device_frame(p) else frame.reliability,
                                       cfg=self.ev.spatial_config.slots)
                o.localization = loc.status
                if loc.status == "localized" and oriented:
                    o.placement, o.slot_id = "verified", loc.selected_slot_id
                elif loc.status == "candidate_only" and loc.reasons == ["provisional_slot"] and oriented:
                    o.placement, o.slot_id = "provisional", loc.selected_slot_id
                elif loc.selected_slot_id or loc.status == "ambiguous":
                    o.placement = "uncertain"
                    o.slot_id = loc.selected_slot_id
                    reasons = list(loc.reasons) + ([] if oriented else ["orientation_inconsistent"])
                    fid = self.f.add("UNCERTAIN_FERRULE_LOCALIZATION", reasons[0] if reasons else loc.status,
                                     "Ferrule cannot be reliably localized to one verified terminal.", evidence="uncertain",
                                     row=row, **ids, observed_value=o.text, observed_obs_ids=[o.obs_id], observed_box_px=o.box,
                                     slot_ids=[c.slot_id for c in loc.candidates if c.inside_tolerance],
                                     supporting_evidence={"localization": loc.model_dump(mode="json")})
                    o.finding_ids.append(fid)
                    targets = [c.slot_id for c in loc.candidates if c.inside_tolerance] or ([o.slot_id] if o.slot_id else [])
                    for sid in targets:
                        if sid in works:
                            works[sid].blocked.append((o.obs_id, fid))
                    if o.slot_id in works:
                        works[o.slot_id].observed.append(o)
                    continue
                else:
                    o.placement = "none"
                    row_model = getattr(model_dev, row)
                    if loc.status == "outside_slots" or (loc.status == "no_slots" and row_model.slot_source == "administrator"):
                        code, reason = "SUSPECTED_EXTRA_FERRULE", ("outside_reference_slots" if loc.status == "outside_slots"
                                                                    else "row_has_no_verified_terminals")
                    elif loc.status == "no_slots":
                        code, reason = "REFERENCE_INCOMPLETE", "row_not_modelled"
                    else:
                        code, reason = "UNCERTAIN_FERRULE_LOCALIZATION", loc.status
                    fid = self.f.add(code, reason, "Ferrule is not at a modelled reference terminal.", evidence="uncertain",
                                     row=row, **ids, observed_value=o.text, observed_obs_ids=[o.obs_id], observed_box_px=o.box,
                                     supporting_evidence={"localization": loc.model_dump(mode="json")})
                    self.unmatched_obs.append(UnmatchedObservation(obs_id=o.obs_id, inspection_device_obs_id=p.insp.obs_id,
                                                                   row=row, text=o.text, box_px=o.box, reason=reason,
                                                                   finding_ids=[fid]))
                    self._attach(p, fid)
                    continue
                works[o.slot_id].observed.append(o)
            else:
                membership = self._signature_membership(a)
                if membership:
                    device_id, row, slot_id = membership
                    if device_id == p.insp.obs_id and slot_id in works:
                        o = self.effective(a.obs_id)
                        o.placement, o.slot_id, o.localization = "provisional", slot_id, "signature_constrained"
                        works[slot_id].observed.append(o)
                elif p.insp.obs_id in {a.best_device_obs_id, a.provider_parent_device_id, *a.candidate_parent_device_ids}:
                    self._uncertain_association(a, p, works, insp_frame, model_dev)

    def _uncertain_association(self, a, p: Pairing | None, works: dict, insp_frame, model_dev) -> None:
        o = self.effective(a.obs_id)
        dup = Reason.PHASE1_DUPLICATE_DETECTION in a.reasons or o.duplicate_flag
        code = "DUPLICATE_DETECTION" if dup else "UNCERTAIN_FERRULE_ASSOCIATION"
        fid = self.f.add(code, a.status.value, "Ferrule ownership or row is not reliably established.", evidence="uncertain",
                         row=a.best_row or "global", **self._ids(p), observed_value=o.text, observed_obs_ids=[o.obs_id],
                         observed_box_px=o.box, supporting_evidence={"association_status": a.status.value,
                                                                     "reasons": [r.value for r in a.reasons]})
        if p is not None:
            self._attach(p, fid)
        self.unmatched_obs.append(UnmatchedObservation(obs_id=o.obs_id, inspection_device_obs_id=p.insp.obs_id if p else None,
                                                       row=a.best_row, text=o.text, box_px=o.box,
                                                       reason="association_not_accepted", finding_ids=[fid]))
        if works and o.box:
            u, _ = insp_frame.to_rel_point(*center(o.box))
            for sw in works.values():
                if (a.best_row in (None, sw.row)) and sw.slot.tolerance_u_min <= u <= sw.slot.tolerance_u_max:
                    sw.blocked.append((o.obs_id, fid))

    def _ferrules_outside_comparable(self) -> None:
        comparable = {p.insp.obs_id: p for p in self.pairings if p.insp and self.comparable(p)}
        by_insp = {p.insp.obs_id: p for p in self.pairings if p.insp}
        reported = {u.obs_id for u in self.unmatched_obs}
        for a in sorted(self.assoc.values(), key=lambda a: a.obs_id):
            if self._redundant_observation(a.obs_id):
                continue
            if a.obs_id in reported:
                continue
            if a.status in ACCEPTED_STATUSES:
                if a.selected_parent_device_id in comparable:
                    continue
                p = by_insp.get(a.selected_parent_device_id)
                o = self.effective(a.obs_id)
                fids = list(self.device_findings.get(self._dev_key(p), [])) if p else []
                self.unmatched_obs.append(UnmatchedObservation(obs_id=a.obs_id, inspection_device_obs_id=a.selected_parent_device_id,
                                                               row=a.selected_row, text=o.text, box_px=o.box,
                                                               reason="parent_device_not_compared", finding_ids=fids))
            else:
                if any(d in comparable for d in {a.best_device_obs_id, a.provider_parent_device_id, *a.candidate_parent_device_ids} - {None}):
                    continue
                self._uncertain_association(a, by_insp.get(a.best_device_obs_id), {}, None, None)
        # Global unassigned ferrules block absence decisions where they overlap a projected slot.
        for sw in self.slot_works:
            for u in self.unmatched_obs:
                if u.box_px and u.inspection_device_obs_id != sw.insp_obs_id and sw.projected and \
                        coverage(sw.projected, u.box_px) > 0.3:
                    sw.blocked.extend((u.obs_id, fid) for fid in (u.finding_ids or [None]))

    # ------------------------------------------------------------------ classification (Modules F, G)
    def _classify_slots(self) -> None:
        for sw in self.slot_works:
            unreliable_ref = [e for e in sw.expected if not e.reliable]
            count = sw.slot.expected_ferrule_count
            if unreliable_ref or (count is not None and count != len(sw.expected)):
                fid = self.f.add("REFERENCE_INCOMPLETE", "reference_slot_expectation_unreliable",
                                 "Reference ferrule expectation at this terminal is unreliable.", evidence="uncertain",
                                 row=sw.row, **self._slot_ids(sw), slot_ids=[sw.slot.slot_id],
                                 expected_obs_ids=[e.obs_id for e in sw.expected],
                                 supporting_evidence={"expected_ferrule_count": count, "reference_observations": len(sw.expected)})
                sw.finding_ids.append(fid)
                sw.status = "REFERENCE_INCOMPLETE"
            certain = [o for o in sw.observed if o.placement in ("verified", "provisional")]
            pool = list(sw.expected)
            for o in sorted(certain, key=lambda o: (o.box[0] if o.box else 0, o.obs_id)):
                if (o.conflict and o.status == "ok" and normalize(o.text) and any(
                        e.reliable and normalize(e.text) == normalize(o.text) for e in pool)):
                    o.reliable = True
                if not o.reliable:
                    sw.unreadable.append(o)
                    continue
                match = next((e for e in pool if e.reliable and normalize(e.text) == normalize(o.text)), None)
                if match:
                    pool.remove(match)
                    match.outcome, match.matched, o.matched = "matched", o.obs_id, match.obs_id
                else:
                    sw.obs_left.append(o)
            sw.exp_left = [e for e in pool if e.reliable]
        exp_count: dict[str, int] = {}
        for d in self.ev.slot_model.devices:
            for s in d.slots():
                for i in s.expected_ferrule_obs_ids:
                    t = normalize(self.ref_obs[i].text) if i in self.ref_obs else ""
                    if t:
                        exp_count[t] = exp_count.get(t, 0) + 1
        obs_count: dict[str, int] = {}
        for sw in self.slot_works:
            for o in sw.observed:
                if o.reliable and o.placement in ("verified", "provisional"):
                    obs_count[normalize(o.text)] = obs_count.get(normalize(o.text), 0) + 1
        # Pass A: unreadable / conflicting observations consume one expectation without a defect claim.
        for sw in self.slot_works:
            for o in sw.unreadable:
                code = ("CONFLICTING_VERIFICATION_EVIDENCE" if o.conflict else
                        "OCCLUSION" if o.status == "occluded" else "UNREADABLE_FERRULE_ID")
                fid = self.f.add(code, o.status if not o.conflict else "verification_conflict",
                                 "Ferrule identity is not reliably readable.", evidence="uncertain", row=sw.row,
                                 **self._slot_ids(sw), slot_ids=[sw.slot.slot_id], observed_value=o.text,
                                 observed_obs_ids=[o.obs_id], observed_box_px=o.box,
                                 expected_value=", ".join(sorted(e.text or "" for e in sw.exp_left)) or None)
                o.finding_ids.append(fid)
                sw.finding_ids.append(fid)
                if sw.exp_left:
                    e = sw.exp_left.pop(0)
                    e.outcome = "unverified"
                sw.status = sw.status or "UNREADABLE_FERRULE_ID"
        # Pass B: relocations and swaps (spatial placement first, identity second).
        for sw in self.slot_works:
            for o in list(sw.obs_left):
                if o not in sw.obs_left:
                    continue
                t = normalize(o.text)
                if exp_count.get(t) != 1 or obs_count.get(t) != 1:
                    continue
                origin = [(sw2, e) for sw2 in self.slot_works if sw2 is not sw for e in sw2.exp_left if normalize(e.text) == t]
                if len(origin) != 1:
                    continue
                sw2, e2 = origin[0]
                back = next(((o2, e1) for o2 in sw2.obs_left for e1 in sw.exp_left
                             if normalize(o2.text) == normalize(e1.text) and exp_count.get(normalize(e1.text)) == 1
                             and obs_count.get(normalize(o2.text)) == 1), None)
                relation = ("position" if (sw.insp_obs_id, sw.row) == (sw2.insp_obs_id, sw2.row) else
                            "row" if sw.insp_obs_id == sw2.insp_obs_id else "device")
                if back:
                    o2, e1 = back
                    ok = (sw.verified and sw2.verified and o.placement == "verified" and o2.placement == "verified"
                          and not sw.blocked and not sw2.blocked)
                    code = "SWAPPED_FERRULES" if ok else "SUSPECTED_FERRULE_DEVIATION"
                    fid = self.f.add(code, f"reciprocal_exchange_{relation}",
                                     f"Ferrules {e1.text!r} and {e2.text!r} are exchanged between two terminals.",
                                     row=sw.row, **self._slot_ids(sw), slot_ids=[sw.slot.slot_id, sw2.slot.slot_id],
                                     expected_value=f"{e1.text} / {e2.text}", observed_value=f"{o.text} / {o2.text}",
                                     expected_obs_ids=[e1.obs_id, e2.obs_id], observed_obs_ids=[o.obs_id, o2.obs_id],
                                     observed_box_px=o.box, projected_expected_box_px=sw.projected,
                                     supporting_evidence={"relation": relation, "slots_verified": [sw.verified, sw2.verified],
                                                          "placements": [o.placement, o2.placement],
                                                          "second_device": self._slot_ids(sw2)})
                    for s_, ob, ex in ((sw, o, e1), (sw2, o2, e2)):
                        s_.obs_left.remove(ob)
                        s_.exp_left.remove(ex)
                        ex.outcome = "relocated"
                        ob.finding_ids.append(fid)
                        s_.finding_ids.append(fid)
                        s_.status = "SWAPPED_FERRULES" if ok else "SUSPECTED_DEVIATION"
                    continue
                ok = sw.verified and sw2.verified and o.placement == "verified" and not sw.blocked
                code = {"position": "WRONG_TERMINAL_POSITION", "row": "FERRULE_WRONG_ROW",
                        "device": "FERRULE_WRONG_DEVICE"}[relation] if ok else "SUSPECTED_FERRULE_DEVIATION"
                fid = self.f.add(code, f"relocated_{relation}",
                                 f"Ferrule {o.text!r} belongs at {sw2.slot.slot_id} but is connected at {sw.slot.slot_id}.",
                                 row=sw.row, **self._slot_ids(sw), slot_ids=[sw.slot.slot_id, sw2.slot.slot_id],
                                 expected_value=", ".join(sorted(e.text or "" for e in sw.exp_left)) or None,
                                 observed_value=o.text, expected_obs_ids=[e2.obs_id, *(e.obs_id for e in sw.exp_left)],
                                 observed_obs_ids=[o.obs_id], observed_box_px=o.box, projected_expected_box_px=sw2.projected,
                                 supporting_evidence={"relation": relation, "expected_location": self._slot_ids(sw2) |
                                                      {"slot_id": sw2.slot.slot_id}, "slots_verified": [sw.verified, sw2.verified],
                                                      "placement": o.placement})
                sw.obs_left.remove(o)
                sw2.exp_left.remove(e2)
                e2.outcome = "relocated"
                o.finding_ids.append(fid)
                sw.finding_ids.append(fid)
                sw2.finding_ids.append(fid)
                sw.relocated_in.append(fid)
                sw.status = code if ok else "SUSPECTED_DEVIATION"
                if sw2.status is None:
                    sw2.status = "RELOCATED_ELSEWHERE"
        # Pass C: wrong identities at the same terminal.
        for sw in self.slot_works:
            while sw.obs_left and sw.exp_left:
                o, e = sw.obs_left.pop(0), sw.exp_left.pop(0)
                ok = sw.verified and o.placement == "verified" and not sw.blocked
                verdict = compare_text(e.text, o.text)
                if verdict == "confusable" and not self.verified_ocr(o.obs_id, o.text):
                    code, reason = "OCR_CONFUSABLE", "ocr_confusable_characters"
                elif ok:
                    code, reason = "WRONG_FERRULE_ID", "identity_differs_at_verified_terminal"
                else:
                    code, reason = "SUSPECTED_FERRULE_DEVIATION", ("provisional_slot" if o.placement == "provisional"
                                                                    else "terminal_not_verified")
                fid = self.f.add(code, reason, f"Expected ferrule {e.text!r}, observed {o.text!r}.", row=sw.row,
                                 **self._slot_ids(sw), slot_ids=[sw.slot.slot_id], expected_value=e.text,
                                 observed_value=o.text, expected_obs_ids=[e.obs_id], observed_obs_ids=[o.obs_id],
                                 expected_box_px=e.box, observed_box_px=o.box, projected_expected_box_px=sw.projected,
                                 evidence=None if code == "WRONG_FERRULE_ID" else "uncertain",
                                 supporting_evidence={"duplicate_observed_id": obs_count.get(normalize(o.text), 0) > 1})
                e.outcome = "replaced"
                o.finding_ids.append(fid)
                sw.finding_ids.append(fid)
                sw.status = sw.status or ("WRONG_FERRULE_ID" if code == "WRONG_FERRULE_ID" else "SUSPECTED_DEVIATION")
        # Pass D: expectations without an observation (Module G).
        for sw in self.slot_works:
            for e in list(sw.exp_left):
                if sw.relocated_in:
                    e.outcome = "replaced"
                    for fid in sw.relocated_in:
                        sw.finding_ids.append(fid)
                    continue
                self._missing_ferrule(sw, e)
        # Pass E: observations without an expectation.
        for sw in self.slot_works:
            for o in list(sw.obs_left):
                self._extra_ferrule(sw, o)
            for o in sw.observed:
                if o.placement == "uncertain" and o.finding_ids:
                    sw.finding_ids.extend(o.finding_ids)
                    sw.status = sw.status or "UNCERTAIN"
            # Attestations that contradict a matched observation.
            att = self.ev.attestations.get(("ferrule_slot", sw.slot.slot_id))
            if att is not None and any(o.matched for o in sw.observed) and sw.status is None:
                fid = self.f.add("CONFLICTING_VERIFICATION_EVIDENCE", "attestation_contradicts_observation",
                                 "An absence attestation exists for a terminal where the expected ferrule was observed.",
                                 row=sw.row, **self._slot_ids(sw), slot_ids=[sw.slot.slot_id], evidence="uncertain",
                                 supporting_evidence={"attestation_sha256": att.attestation_sha256})
                sw.finding_ids.append(fid)
            if sw.blocked and sw.status is None and not sw.expected and not sw.observed:
                sw.status = "UNCERTAIN"
            if sw.status is None:
                matched = [o for o in sw.observed if o.matched]
                if not sw.expected and not sw.observed:
                    sw.status = "EMPTY_AS_EXPECTED"
                elif matched and len(matched) == len(sw.expected):
                    provisional = any(o.placement == "provisional" for o in matched)
                    sw.status = "MATCH_PROVISIONAL" if provisional else "MATCH"
                else:
                    sw.status = "UNCERTAIN"

    def _slot_ids(self, sw: SlotWork) -> dict:
        return {"reference_device_obs_id": sw.ref_obs_id, "reference_device_key": sw.ref_key,
                "inspection_device_obs_id": sw.insp_obs_id}

    def _missing_ferrule(self, sw: SlotWork, e: Exp) -> None:
        frame = self.insp_frames[sw.insp_obs_id]
        d = self.insp_devices[sw.insp_obs_id]
        p = next(q for q in self.pairings if q.insp and q.insp.obs_id == sw.insp_obs_id)
        failed = []
        if not sw.verified:
            failed.append("terminal_not_verified")
        if frame.reliability != "reliable" or d.visibility.status != "visible":
            failed.append("device_geometry_unreliable")
        if getattr(d.rows, sw.row) not in ("present", "empty"):
            failed.append("row_not_fully_visible")
        if not sw.projected_inside:
            failed.append("projected_area_outside_image")
        if not self.orientation_consistent(p):
            failed.append("orientation_inconsistent")
        if not self.insp_complete:
            failed.append("inspection_coverage_incomplete")
        if not self.images_verified:
            failed.append("image_identity_unverified")
        if sw.blocked:
            failed.append("conflicting_or_unresolved_observations")
        att = self.ev.attestations.get(("ferrule_slot", sw.slot.slot_id))
        if att is None:
            failed.append("no_positive_absence_evidence")
        elif coverage(att.region_px, sw.projected) < self.cfg.evidence.attestation_min_coverage:
            failed.append("attestation_does_not_cover_expected_region")
        common = dict(row=sw.row, **self._slot_ids(sw), slot_ids=[sw.slot.slot_id], expected_value=e.text,
                      expected_obs_ids=[e.obs_id], expected_box_px=e.box, projected_expected_box_px=sw.projected,
                      supporting_evidence={"failed_conditions": failed,
                                           "attestation_sha256": att.attestation_sha256 if att else None,
                                           "projected_inside_image": sw.projected_inside,
                                           "blocking_observations": sorted({b[0] for b in sw.blocked})})
        if att is None and sw.blocked:
            # An unresolved observation may occupy this terminal; it is already reported, so no
            # second finding is created for the same physical uncertainty.
            e.outcome = "unverified"
            sw.exp_left.remove(e)
            sw.finding_ids.extend(f for _, f in sw.blocked if f)
            sw.status = sw.status or "UNCERTAIN"
            if not any(f for _, f in sw.blocked):
                fid = self.f.add("SUSPECTED_MISSING_FERRULE", "conflicting_or_unresolved_observations",
                                 f"No reliable ferrule observed for expected {e.text!r}.", **common)
                sw.finding_ids.append(fid)
            return
        if not failed:
            fid = self.f.add("MISSING_FERRULE", "absence_attested", f"Expected ferrule {e.text!r} is missing.", **common)
            e.outcome, status = "missing", "MISSING_FERRULE"
        elif att is not None and "conflicting_or_unresolved_observations" in failed:
            fid = self.f.add("CONFLICTING_VERIFICATION_EVIDENCE", "attestation_conflicts_with_observations",
                             "Absence attestation conflicts with unresolved observations.", evidence="uncertain", **common)
            e.outcome, status = "suspected_missing", "UNCERTAIN"
        else:
            fid = self.f.add("SUSPECTED_MISSING_FERRULE", failed[0],
                             f"No ferrule observed for expected {e.text!r}; absence is not confirmed.", **common)
            e.outcome, status = "suspected_missing", "SUSPECTED_MISSING_FERRULE"
        sw.exp_left.remove(e)
        sw.finding_ids.append(fid)
        sw.status = sw.status or status

    def _extra_ferrule(self, sw: SlotWork, o: Obs) -> None:
        certain = [x for x in sw.observed if x.placement in ("verified", "provisional")]
        dup = o.duplicate_flag or any(x is not o and x.box and o.box and iou(x.box, o.box) >= self.cfg.ferrules.duplicate_iou
                                      for x in certain)
        count, cap = sw.slot.expected_ferrule_count, sw.slot.capacity
        common = dict(row=sw.row, **self._slot_ids(sw), slot_ids=[sw.slot.slot_id], observed_value=o.text,
                      observed_obs_ids=[o.obs_id], observed_box_px=o.box, projected_expected_box_px=sw.projected,
                      supporting_evidence={"expected_ferrule_count": count, "capacity": cap,
                                           "observed_at_terminal": len(certain)})
        if dup:
            fid = self.f.add("DUPLICATE_DETECTION", "overlapping_ferrule_detections",
                             "Ferrule may be a duplicate detection.", evidence="uncertain", **common)
            status = "DUPLICATE_DETECTION"
        elif (sw.verified and o.placement == "verified" and count is not None and len(certain) > count
              and not sw.blocked and self.insp_complete):
            fid = self.f.add("EXTRA_FERRULE", "exceeds_verified_ferrule_count",
                             f"Ferrule {o.text!r} is not expected at this verified terminal.", **common)
            status = "EXTRA_FERRULE"
        else:
            reason = "terminal_not_verified" if not sw.verified else (
                "verified_count_unavailable" if count is None else "conflicting_or_unresolved_observations")
            fid = self.f.add("SUSPECTED_EXTRA_FERRULE", reason, f"Unexpected ferrule {o.text!r}; surplus is not confirmed.",
                             evidence="uncertain", **common)
            status = "SUSPECTED_EXTRA_FERRULE"
        sw.obs_left.remove(o)
        o.finding_ids.append(fid)
        sw.finding_ids.append(fid)
        sw.status = sw.status or status

    # ------------------------------------------------------------------ assembly (Module H)
    def _verdict(self, fids: Iterable[str], passing: bool) -> Verdict:
        cats = {self.f.category(i) for i in fids}
        if "error" in cats:
            return Verdict.ERROR
        if "defect" in cats:
            return Verdict.FAIL
        if "incomplete" in cats or not passing:
            return Verdict.INCOMPLETE
        return Verdict.PASS

    def _slot_result(self, sw: SlotWork) -> SlotComparison:
        # A provisional slot can support a positive match when the actual OCR and
        # geometric localization agree. It cannot confirm absence or a defect.
        fids = sorted(dict.fromkeys(sw.finding_ids))
        passing = sw.status in PASS_SLOT or sw.status == "MATCH_PROVISIONAL"
        if not passing and not any(self.f.category(i) in ("defect", "incomplete", "error") for i in fids):
            fids.append(self._inconclusive("terminal_not_fully_matched",
                "The required terminal evidence could not be reliably matched.", row=sw.row,
                **self._slot_ids(sw), slot_ids=[sw.slot.slot_id], projected_expected_box_px=sw.projected))
        observed = []
        for o in sorted(sw.observed, key=lambda o: (o.box[0] if o.box else 0, o.obs_id)):
            ofids = sorted(dict.fromkeys(o.finding_ids))
            ok = bool(o.matched) and o.placement in ("verified", "provisional")
            observed.append(ObservedFerrule(obs_id=o.obs_id, text=o.text, status=o.status, text_source=o.source,
                                            human_corrected=o.human, ocr_reliable=o.reliable, box_px=o.box,
                                            association_status=o.association, localization_status=o.localization,
                                            placement=o.placement, verdict=self._verdict(ofids, ok),
                                            matched_expected_obs_id=o.matched, finding_ids=ofids))
        s = sw.slot
        return SlotComparison(
            slot_id=s.slot_id, row=sw.row, position_index=s.position_index, verification_status=s.verification_status,
            capacity=s.capacity, expected_ferrule_count=s.expected_ferrule_count,
            expected=[ExpectedFerrule(obs_id=e.obs_id, text=e.text, status=e.status, reliable=e.reliable, box_px=e.box,
                                      outcome=e.outcome, matched_observed_obs_id=e.matched) for e in sw.expected],
            observed=observed, projected_expected_box_px=sw.projected, projected_inside_image=sw.projected_inside,
            status="MATCH" if sw.status == "MATCH_PROVISIONAL" and passing else sw.status,
            verdict=self._verdict(fids, passing), finding_ids=fids)

    def _not_compared_rows(self, model_dev) -> tuple[RowComparison, RowComparison]:
        rows = []
        for row in ("upper", "lower"):
            rm = getattr(model_dev, row)
            rows.append(RowComparison(row=row, slot_source=rm.slot_source, row_visibility_reference=rm.row_visibility, slots=[
                SlotComparison(slot_id=s.slot_id, row=row, position_index=s.position_index,
                               verification_status=s.verification_status, capacity=s.capacity,
                               expected_ferrule_count=s.expected_ferrule_count,
                               expected=[ExpectedFerrule(**{k: v for k, v in vars(self.ref_expected(i)).items()
                                                            if k in ("obs_id", "text", "status", "reliable")},
                                                         box_px=self.ref_expected(i).box) for i in s.expected_ferrule_obs_ids],
                               status="NOT_COMPARED", verdict=Verdict.INCOMPLETE) for s in rm.slots]))
        return rows[0], rows[1]

    def _assemble(self):
        devices: list[DeviceComparison] = []
        works_by_dev: dict[str, list[SlotWork]] = {}
        for sw in self.slot_works:
            works_by_dev.setdefault(sw.ref_obs_id + "|" + sw.insp_obs_id, []).append(sw)
        for p in self.pairings:
            self._required_device_inconclusive(p, self.device_findings.get(self._dev_key(p), []))
            key = self._dev_key(p)
            model_dev = self.model_by_obs.get(p.ref.obs_id) if p.ref else None
            dev_fids = sorted(dict.fromkeys(self.device_findings.get(key, [])))
            label = self.label_results.get(key) or LabelComparison(status="NOT_COMPARED", verdict=Verdict.INCOMPLETE)
            upper = lower = None
            slot_results: list[SlotComparison] = []
            if key in works_by_dev:
                rows = {}
                for row in ("upper", "lower"):
                    rm = getattr(model_dev, row)
                    slots = [self._slot_result(sw) for sw in works_by_dev[key] if sw.row == row]
                    slot_results += slots
                    rows[row] = RowComparison(row=row, slot_source=rm.slot_source, row_visibility_reference=rm.row_visibility,
                                              row_visibility_inspection=getattr(self.insp_devices[p.insp.obs_id].rows, row),
                                              slots=slots)
                upper, lower = rows["upper"], rows["lower"]
            elif model_dev is not None:
                upper, lower = self._not_compared_rows(model_dev)
                slot_results = [*upper.slots, *lower.slots]
            all_fids = dev_fids + label.finding_ids + [i for s in slot_results for i in s.finding_ids]
            passing = (self.comparable(p) and label.verdict == Verdict.PASS and all(s.verdict == Verdict.PASS for s in slot_results))
            proj = self._projected_device(p) if p.ref and p.ref.has_box else None
            devices.append(DeviceComparison(
                reference_device_obs_id=p.ref.obs_id if p.ref else None,
                reference_device_key=model_dev.reference_device_key if model_dev else None,
                inspection_device_obs_id=p.insp.obs_id if p.insp else None,
                expected_device_type=p.ref.device_type if p.ref else None,
                observed_device_type=p.insp.device_type if p.insp else None,
                correspondence_status=p.status, modelled_in_reference=model_dev is not None,
                expected_box_px=ibox(p.ref.box) if p.ref and p.ref.has_box else None,
                observed_box_px=ibox(p.insp.box) if p.insp and p.insp.has_box else None,
                projected_expected_box_px=ibox(proj), label=label, upper=upper, lower=lower,
                verdict=self._verdict(all_fids, passing), finding_ids=dev_fids))
        order = {d.obs_id: k for k, d in enumerate(self.ref_devices.values())}
        iorder = {d.obs_id: k for k, d in enumerate(self.insp_devices.values())}
        devices.sort(key=lambda d: (0, order[d.reference_device_obs_id]) if d.reference_device_obs_id
                     else (1, iorder[d.inspection_device_obs_id]))
        correspondences = [DeviceCorrespondence(
            reference_device_obs_id=p.ref.obs_id if p.ref else None,
            reference_device_key=self.model_by_obs[p.ref.obs_id].reference_device_key if p.ref and p.ref.obs_id in self.model_by_obs else None,
            inspection_device_obs_id=p.insp.obs_id if p.insp else None, status=p.status, reliable=p.reliable, cost=p.cost,
            margin=p.margin, label_corroboration=p.label_corroboration, reasons=p.reasons) for p in self.pairings]
        correspondences.sort(key=lambda c: (0, order[c.reference_device_obs_id]) if c.reference_device_obs_id
                             else (1, iorder[c.inspection_device_obs_id]))
        seen, unmatched = set(), []
        for u in sorted(self.unmatched_obs, key=lambda u: u.obs_id):
            if u.finding_ids and not self.f.operator_ids(u.finding_ids):
                continue
            if u.obs_id not in seen:
                seen.add(u.obs_id)
                unmatched.append(u.model_copy(update={"finding_ids": sorted(dict.fromkeys(u.finding_ids))}))
        self.f.log_diagnostics()
        return (self.f.clean_references(devices), correspondences, self.f.clean_references(unmatched),
                self.f.clean_references(self.f.sorted()))
