"""Phase 5 wiring comparator (Modules B, D, E, F, G, H) on top of the Phase 4 comparator.

Per reliably matched device and row:

1. Membership. Ferrules with an accepted Phase 2 association to the device row are members.
   An ambiguous association (boundary zone or small device/row margin only) is resolved
   when exactly one of its geometric candidates has an approved position within tolerance
   in that candidate's own device frame ("signature_constrained"). OCR is never used for
   membership. Unresolved observations overlapping a row region block that row.
2. Fast positive path. Equal position-group counts, index-wise positions within tol_u and
   tol_v, exact OCR multisets per position, consistent spacing, reliable membership,
   sufficient coverage and no blocking observations -> MATCH.
3. Detailed path. Monotonic geometric alignment (sequence.py), then identity comparison,
   then cross-row/device classification (swap, relocation, wrong ID), then evidence-gated
   absence and surplus decisions.

The comparator makes no AI requests. A confirmed missing ferrule or device needs a sealed
absence-verification decision or an administrator attestation for the exact projected region.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

from inspection_engine.coordinates import iou
from inspection_engine.issue_policy import redundant_ferrule_observations
from inspection_engine.quality_policy import recapture_reason
from spatial_engine.geometry import DeviceFrame, center, r6
from spatial_engine.schemas import ACCEPTED_STATUSES, Reason

from .comparison import Comparator, RESOLVABLE_ASSOCIATION_REASONS, coverage, ibox, inside
from .correspondence import Pairing
from .schemas import DeviceComparison, DeviceCorrespondence, LabelComparison, UnmatchedObservation, Verdict
from .schemas_v2 import Diagnostic, DeviceWiring, FerruleWiring, RowWiring, WiringCheck
from .sequence import align_with_offset, group_positions
from .text import compare as compare_text, normalize

RESOLVABLE = RESOLVABLE_ASSOCIATION_REASONS


@dataclass
class Member:
    obs: object                     # comparison.Obs
    u: float
    v: float
    w: float
    h: float
    basis: str                      # phase2_accepted | signature_constrained | geometry_constrained
    device_obs_id: str
    row: str
    duplicate: bool = False

    @property
    def obs_id(self):
        return self.obs.obs_id


@dataclass
class ExpItem:
    pos: object                     # PositionSignature
    ferrule: object                 # FerruleSignature
    state: str = "open"             # open | matched | consumed | relocated | replaced | missing
    member: Member | None = None
    status: str | None = None
    finding_ids: list = field(default_factory=list)
    du: float | None = None
    dv: float | None = None
    within: bool | None = None
    reasons: list = field(default_factory=list)


@dataclass
class RowWork:
    p: Pairing
    sig_dev: object
    sig_row: object
    row: str
    frame: DeviceFrame
    inspection_state: str
    members: list = field(default_factory=list)
    blockers: list = field(default_factory=list)          # (obs_id, finding_id, box)
    exp: list = field(default_factory=list)               # ExpItem
    extra: list = field(default_factory=list)             # (Member, status, finding_ids)
    pairs: list = field(default_factory=list)             # (exp_group_index, obs_group)
    offset: float = 0.0
    path: str = "detailed"
    checks: list = field(default_factory=list)
    finding_ids: list = field(default_factory=list)
    region: list | None = None
    region_inside: bool = False
    coverage_ok: bool = False
    oriented: bool = True
    positive_frame: bool = False

    @property
    def key(self):
        return (self.sig_dev.device_key, self.row)


class WiringComparator(Comparator):
    def __init__(self, ev, cfg, sim, alignment, pairings, signature, wcfg, absence=None):
        super().__init__(ev, cfg, sim, alignment, pairings)
        self.sig, self.wcfg, self.absence = signature, wcfg, absence
        self.tol = wcfg.tolerance
        self.sig_by_obs = {d.device_obs_id: d for d in signature.devices}
        # The approved, explicitly complete wiring signature establishes the reference inventory.
        self.ref_quality = ("verified", [])
        self.rows: dict[tuple, RowWork] = {}
        self.diagnostics: list[Diagnostic] = []
        self.absence_used = 0
        self.handled: set[str] = set()

    # ------------------------------------------------------------------ run
    def run(self):
        q, policy = self.ev.inspection.perception.image_quality, self.wcfg.quality
        reason = recapture_reason(q, blur=policy.severe_blur_score_below, dark=policy.severe_dark_fraction_above,
                                  clipped=policy.severe_clipped_fraction_above)
        if reason:
            self._inconclusive("image_recapture_required", reason)
            return [], [], [], self.f.sorted(), [], []
        self._global_findings_v2()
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
        wired = [p for p in self.pairings if self.comparable(p) and p.ref.obs_id in self.sig_by_obs]
        for p in wired:
            self._prepare_rows(p)
        self._membership(wired)
        for rw in self.rows.values():
            self._compare_row(rw)
        self._classify_cross()
        self._resolve_remaining()
        self._outside_observations()
        return self._assemble_v2()

    # ------------------------------------------------------------------ global
    def _global_findings_v2(self):
        ev = self.ev
        self._check_identity_evidence()
        if not self.sig.approval.completeness_confirmed:
            self.f.add("REFERENCE_INCOMPLETE", "reference_image_review_with_unresolved_evidence",
                       "The reviewed reference contains unresolved evidence. A complete wiring match cannot be confirmed.",
                       evidence="uncertain", supporting_evidence={
                           "unassigned_reference_observations": list(self.sig.unassigned_reference_observations)})
            self._reference_inventory()
        for _, message in ev.notes:
            self.f.add("EVIDENCE_NOT_VERIFIED", "evidence_identity_not_recomputed", message, evidence="uncertain")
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
        q = ev.inspection.perception.image_quality
        qp = self.wcfg.quality
        severe = []
        if q.blur_score is not None and q.blur_score < qp.severe_blur_score_below:
            severe.append("severe_blur")
        if q.dark_fraction is not None and q.dark_fraction > qp.severe_dark_fraction_above:
            severe.append("severe_darkness")
        if q.clipped_fraction is not None and q.clipped_fraction > qp.severe_clipped_fraction_above:
            severe.append("severe_clipping")
        if severe:
            self.f.add("INCOMPLETE_INSPECTION_COVERAGE", "severe_image_quality",
                       "The global image quality estimate is low. Required observations are evaluated individually.", evidence="uncertain",
                       supporting_evidence={"conditions": severe, "blur_score": q.blur_score,
                                            "dark_fraction": q.dark_fraction, "clipped_fraction": q.clipped_fraction})
        elif q.warnings:
            self.diagnostics.append(Diagnostic(code="IMAGE_QUALITY_NOTE", message="Mild image-quality warning; required "
                                               "observations are evaluated individually.",
                                               detail={"warnings": list(q.warnings), "blur_score": q.blur_score}))
        if self.alignment and not self.alignment.reliable and self.alignment.reference_devices and \
                self.alignment.inspection_devices:
            self.f.add("UNRELIABLE_ALIGNMENT", (self.alignment.reasons or ["alignment_unreliable"])[0],
                       "Reference-to-inspection device alignment is not reliable; correspondences are not confirmed.",
                       evidence="uncertain", supporting_evidence=self.alignment.model_dump(mode="json"))
        mq = ev.slot_model.quality.status
        if mq != "verified":
            self.diagnostics.append(Diagnostic(code="TERMINAL_MODEL_PROVISIONAL", message="Terminal geometry is not "
                                               "independently verified; rows are compared with the approved wiring signature.",
                                               detail={"slot_model_quality": mq}))

    def _reference_inventory(self):
        """Unassigned reference evidence matters when it could belong to an inspected row."""
        known = [f for d in self.sig.devices for pos in d.positions() for f in pos.ferrules]
        for oid in self.sig.unassigned_reference_observations:
            o = self.ref_obs.get(oid)
            # Reference signature boxes are relative. Compare in each device frame.
            duplicate = bool(o and o.box_px and any(
                (original := self.ref_obs.get(f.obs_id)) and original.box_px and normalize(o.text) == normalize(f.text)
                and iou(o.box_px, original.box_px) >= self.cfg.ferrules.duplicate_iou for f in known))
            relevant = not (o and o.box_px)
            if o and o.box_px:
                for d in self.sig.devices:
                    frame = DeviceFrame.from_box(d.box_px, d.frame_angle_deg)
                    u, v = frame.to_rel_point(*center(o.box_px))
                    for row in (d.upper, d.lower):
                        if -self.tol.boundary_expansion_u <= u <= 1 + self.tol.boundary_expansion_u and row.band_v[0] - self.tol.max_v <= v <= row.band_v[1] + self.tol.max_v:
                            relevant = True
            if relevant and not duplicate:
                self._inconclusive("reference_required_observation_unresolved",
                    "An unassigned reference observation may belong to a required row. Review the reference inventory.",
                    expected_obs_ids=[oid], expected_box_px=ibox(o.box_px) if o else None)

    # ------------------------------------------------------------------ devices (absence evidence for devices)
    def _absence_decision(self, kind, target, projected):
        """Return (attestation_or_decision_sha, failed_reason) for one projected target."""
        need = self.wcfg.absence.min_region_coverage
        dec = self.absence.decision(kind, target) if self.absence else None
        att = self.ev.attestations.get(({"ferrule_position": "ferrule_slot"}.get(kind, kind), target))
        if dec is not None and dec.outcome == "occupied":
            return None, "verification_reports_occupied", dec
        if dec is not None and dec.outcome == "confirmed_empty":
            if projected and coverage(dec.region_px, projected) >= need:
                self.absence_used += 1
                return ("verification", self.absence.evidence_sha256), None, dec
            return None, "verification_region_mismatch", dec
        if att is not None:
            if projected and coverage(att.region_px, projected) >= need:
                return ("attestation", att.attestation_sha256), None, dec
            return None, "attestation_does_not_cover_expected_region", dec
        if dec is not None:
            return None, f"verification_{dec.outcome}", dec
        return None, "no_positive_absence_evidence", None

    def _missing_device(self, p, ids):
        if p.ref.obs_id not in self.model_by_obs:
            return
        proj = self._projected_device(p) if p.ref.has_box else None
        reasons = []
        if not (self.alignment and self.alignment.reliable and proj):
            reasons.append("alignment_unreliable")
        elif not inside(proj, self.width, self.height):
            self._attach(p, self.f.add("INCOMPLETE_INSPECTION_COVERAGE", "expected_device_outside_inspection_crop",
                                       "The expected device position is outside the inspection crop.", evidence="uncertain",
                                       row="device", **ids, projected_expected_box_px=ibox(proj),
                                       expected_box_px=ibox(p.ref.box)))
            return
        conflict = False
        if proj:
            for d in self.insp_devices.values():
                if d.device.box_px and coverage(d.device.box_px, proj) > self.cfg.correspondence.region_overlap_conflict:
                    reasons.append("inspection_device_overlaps_expected_region"); conflict = True
                    break
            h = proj[3] - proj[1]
            region = [proj[0], proj[1] - h, proj[2], proj[3] + h]
            for o in self.insp_obs.values():
                if o.box_px:
                    cx, cy = center(o.box_px)
                    if region[0] <= cx <= region[2] and region[1] <= cy <= region[3]:
                        reasons.append("observations_in_expected_region"); conflict = True
                        break
        if not self.insp_complete:
            reasons.append("inspection_coverage_incomplete")
        if not self.images_verified:
            reasons.append("image_identity_unverified")
        key = self.model_by_obs[p.ref.obs_id].reference_device_key
        evidence, failed, dec = self._absence_decision("device", key, ibox(proj))
        if failed:
            reasons.append(failed)
        common = dict(row="device", **ids, expected_value=p.ref.device_type, expected_box_px=ibox(p.ref.box),
                      projected_expected_box_px=ibox(proj),
                      supporting_evidence={"failed_conditions": reasons, "absence_evidence": evidence})
        if not reasons:
            fid = self.f.add("MISSING_DEVICE", f"absence_{evidence[0]}", "Expected device is absent at its approved position.", **common)
        elif evidence is not None and conflict:
            fid = self.f.add("CONFLICTING_VERIFICATION_EVIDENCE", "absence_conflicts_with_observations",
                             "Absence evidence conflicts with observations in the expected region.", evidence="uncertain", **common)
        else:
            fid = self.f.add("SUSPECTED_MISSING_DEVICE", reasons[0],
                             "Reference device has no corresponding inspection device; absence is not confirmed.", **common)
        self._attach(p, fid)

    # ------------------------------------------------------------------ rows
    def _label(self, p):
        sd = self.sig_by_obs.get(p.ref.obs_id)
        if sd and sd.label.state == "unresolved":
            fid = self.f.add("REFERENCE_INCOMPLETE", "reference_label_unreliable",
                             "The reference device label is unresolved.", evidence="uncertain",
                             row="label", **self._ids(p), expected_obs_ids=[sd.label.obs_id])
            required = self._inconclusive("required_label_unresolved", "The required reference device label is unresolved.",
                                          row="label", **self._ids(p), expected_obs_ids=[sd.label.obs_id])
            self.label_results[self._dev_key(p)] = LabelComparison(
                status="REFERENCE_UNRELIABLE", verdict=Verdict.INCOMPLETE, expected_obs_id=sd.label.obs_id, finding_ids=[fid, required])
            return
        super()._label(p)

    def _prepare_rows(self, p):
        sd = self.sig_by_obs[p.ref.obs_id]
        fr = self.insp_frames[p.insp.obs_id]
        frame = DeviceFrame.from_box(fr.box_px, fr.transform.angle_deg if fr.transform else 0.0)
        dev = self.insp_devices[p.insp.obs_id]
        oriented = self.orientation_consistent(p)
        for row in ("upper", "lower"):
            srow = sd.row(row)
            vmax = max([pos.tol_v for pos in srow.positions] or [self.tol.min_v])
            hx = self.tol.boundary_expansion_u
            region = frame.from_rel_box([-hx, srow.band_v[0] - vmax, 1 + hx, srow.band_v[1] + vmax])
            rw = RowWork(p, sd, srow, row, frame, getattr(dev.rows, row), region=ibox(region),
                         region_inside=inside(region, self.width, self.height), oriented=oriented)
            rw.coverage_ok = rw.region_inside and rw.inspection_state in ("present", "empty") and \
                fr.reliability == "reliable" and dev.visibility.status == "visible"
            # A visibility estimate alone cannot invalidate positively observed positions.
            # Absence and surplus still use the stricter coverage_ok gate.
            rw.positive_frame = self._positive_device_frame(p)
            rw.exp = [ExpItem(pos, f) for pos in srow.positions for f in pos.ferrules]
            self.rows[rw.key] = rw

    def _rel(self, frame, box):
        u, v = frame.to_rel_point(*center(box))
        rel = frame.to_rel_box(box)
        return u, v, rel[2] - rel[0], rel[3] - rel[1]

    def _fits(self, rw: RowWork, u, v) -> bool:
        return any(abs(u - pos.u_center) <= pos.tol_u and
                   any(abs(v - f.v) <= pos.tol_v for f in pos.ferrules) for pos in rw.sig_row.positions)

    def _in_region(self, rw: RowWork, box) -> bool:
        if not rw.region or not box:
            return False
        cx, cy = center(box)
        r = rw.region
        return r[0] <= cx <= r[2] and r[1] <= cy <= r[3]

    def _membership(self, wired):
        by_insp = {p.insp.obs_id: p for p in wired}
        redundant = redundant_ferrule_observations(self.insp_obs.values())
        for a in sorted(self.assoc.values(), key=lambda a: a.obs_id):
            o = self.effective(a.obs_id)
            if (a.obs_id in redundant and not o.conflict and
                    self.effective(redundant[a.obs_id]).reliable):
                self.f.add("DUPLICATE_DETECTION", "unreadable_repeat_of_readable_box",
                           "An unreadable repeat shares the exact box of a readable observation.",
                           evidence="uncertain", observed_obs_ids=[a.obs_id, redundant[a.obs_id]], observed_box_px=o.box)
                self.handled.add(a.obs_id)
                continue
            if a.status in ACCEPTED_STATUSES:
                if a.selected_parent_device_id in by_insp:
                    rw = self.rows[(self.sig_by_obs[by_insp[a.selected_parent_device_id].ref.obs_id].device_key, a.selected_row)]
                    u, v, w_, h_ = self._rel(rw.frame, a.ferrule_box_px)
                    rw.members.append(Member(o, u, v, w_, h_, "phase2_accepted", a.selected_parent_device_id, a.selected_row,
                                             duplicate=o.duplicate_flag))
                    self.handled.add(a.obs_id)
                continue
            resolvable = (a.ferrule_box_px is not None and a.status.value in ("ambiguous", "insufficient_evidence")
                          and set(a.reasons) <= RESOLVABLE)
            fits = []
            if resolvable:
                for c in a.candidates:
                    if c.passed_gates and c.device_obs_id in by_insp:
                        rw = self.rows[(self.sig_by_obs[by_insp[c.device_obs_id].ref.obs_id].device_key, c.row)]
                        u, v, w_, h_ = self._rel(rw.frame, a.ferrule_box_px)
                        if self._fits(rw, u, v):
                            fits.append((rw, u, v, w_, h_))
                # A candidate outside the wired devices (for example an unmatched or partial device) keeps it unresolved.
                if any(c.passed_gates and c.device_obs_id not in by_insp for c in a.candidates):
                    fits = []
            if len(fits) == 1:
                rw, u, v, w_, h_ = fits[0]
                rw.members.append(Member(o, u, v, w_, h_, "signature_constrained", rw.p.insp.obs_id, rw.row))
                self.handled.add(a.obs_id)
                continue
            # A distinct surplus may fall outside every approved position. A
            # single physical row can still establish ownership from its frame.
            if resolvable and not fits and all(not c.passed_gates or c.device_obs_id in by_insp for c in a.candidates):
                physical = []
                for c in a.candidates:
                    if not c.passed_gates or c.device_obs_id not in by_insp:
                        continue
                    rw = self.rows[(self.sig_by_obs[by_insp[c.device_obs_id].ref.obs_id].device_key, c.row)]
                    u, v, w_, h_ = self._rel(rw.frame, a.ferrule_box_px)
                    if rw.positive_frame and rw.oriented and 0 <= u <= 1 and self._in_region(rw, a.ferrule_box_px):
                        physical.append((rw, u, v, w_, h_))
                if len(physical) == 1:
                    rw, u, v, w_, h_ = physical[0]
                    rw.members.append(Member(o, u, v, w_, h_, "geometry_constrained", rw.p.insp.obs_id, rw.row))
                    self.handled.add(a.obs_id)
                    continue
            touching = [rw for rw in self.rows.values() if self._in_region(rw, a.ferrule_box_px)]
            if not touching:
                continue        # handled by _outside_observations
            dup = Reason.PHASE1_DUPLICATE_DETECTION in a.reasons or o.duplicate_flag
            code = "DUPLICATE_DETECTION" if dup else "UNCERTAIN_FERRULE_ASSOCIATION"
            first = touching[0]
            fid = self.f.add(code, a.status.value, "Ferrule ownership or row is not reliably established.",
                             evidence="uncertain", row=first.row, **self._ids(first.p), observed_value=o.text,
                             observed_obs_ids=[o.obs_id], observed_box_px=o.box,
                             supporting_evidence={"association_status": a.status.value,
                                                  "reasons": [r.value for r in a.reasons],
                                                  "signature_fits": len(fits)})
            for rw in touching:
                rw.blockers.append((o.obs_id, fid, o.box))
            self.unmatched_obs.append(UnmatchedObservation(obs_id=o.obs_id, inspection_device_obs_id=first.p.insp.obs_id,
                                                           row=first.row, text=o.text, box_px=o.box,
                                                           reason="association_not_accepted", finding_ids=[fid]))
            self.handled.add(a.obs_id)
        for rw in self.rows.values():
            # Collapse repeated detections of the same readable object. Conflicting
            # overlapping readings remain unresolved and cannot produce a match.
            kept = []
            for m in sorted(rw.members, key=lambda m: (m.basis != "phase2_accepted", m.obs_id)):
                same = next((x for x in kept if x.obs.reliable and m.obs.reliable and x.obs.box and m.obs.box and
                             normalize(x.obs.text) == normalize(m.obs.text) and
                             iou(x.obs.box, m.obs.box) >= self.cfg.ferrules.duplicate_iou), None)
                if same:
                    self.f.add("DUPLICATE_DETECTION", "same_readable_physical_observation", "Repeated detection of one ferrule.",
                               evidence="uncertain", row=rw.row, **self._ids(rw.p),
                               observed_obs_ids=[same.obs_id, m.obs_id], observed_box_px=m.obs.box)
                    continue
                m.duplicate = False
                kept.append(m)
            rw.members = kept
            for m in kept:
                m.duplicate = any(x is not m and x.obs.box and m.obs.box and
                                  iou(x.obs.box, m.obs.box) >= self.cfg.ferrules.duplicate_iou for x in kept)
            remaining = []
            for oid, fid, box in rw.blockers:
                o = self.effective(oid)
                if o.reliable and box and any(m.obs.reliable and m.obs.box and normalize(m.obs.text) == normalize(o.text)
                                              and iou(m.obs.box, box) >= self.cfg.ferrules.duplicate_iou for m in kept):
                    continue
                remaining.append((oid, fid, box))
            rw.blockers = remaining

    def _projection(self, rw: RowWork, pos):
        v0 = min(f.rel_box[1] for f in pos.ferrules)
        v1 = max(f.rel_box[3] for f in pos.ferrules)
        return ibox(rw.frame.from_rel_box([pos.u_min + rw.offset, v0, pos.u_max + rw.offset, v1]))

    def _compare_row(self, rw: RowWork):
        if rw.sig_row.completeness == "unresolved":
            rw.path = "not_compared"
            rw.exp = []
            rw.members = []
            rw.coverage_ok = False
            fid = self.f.add("REFERENCE_INCOMPLETE", "reference_row_unresolved",
                             f"The reference {rw.row} row of {rw.sig_dev.device_key} is unresolved.",
                             evidence="uncertain", row=rw.row, **self._ids(rw.p))
            rw.finding_ids.append(fid)
            return
        tol = self.tol
        positions = list(rw.sig_row.positions)
        members = sorted(rw.members, key=lambda m: (m.u, m.obs_id))
        groups = group_positions(members, lambda m: m.u, lambda m: m.w, tol.stack_merge_fraction)
        g_u = [sum(m.u for m in g) / len(g) for g in groups]
        rw.checks.append(WiringCheck(name="coverage", passed=rw.coverage_ok,
                                     observed={"row_state": rw.inspection_state, "region_inside_image": rw.region_inside}))
        rw.checks.append(WiringCheck(name="count", passed=len(members) == rw.sig_row.expected_count,
                                     observed=len(members), limit=rw.sig_row.expected_count))
        rw.checks.append(WiringCheck(name="orientation", passed=rw.oriented))
        if rw.blockers:
            rw.checks.append(WiringCheck(name="unresolved_observations", passed=False, observed=len(rw.blockers)))
        # ---- fast positive path
        positive_coverage = self._positive_coverage(rw)
        if (positive_coverage and rw.oriented and not rw.blockers and len(groups) == len(positions)
                and len(members) == rw.sig_row.expected_count and not any(m.duplicate for m in members)):
            ok = True
            for pos, g in zip(positions, groups):
                if len(g) != len(pos.ferrules) or not all(m.obs.reliable for m in g):
                    ok = False; break
                if sorted(normalize(m.obs.text) for m in g) != sorted(normalize(f.text) for f in pos.ferrules):
                    ok = False; break
                if abs(sum(m.u for m in g) / len(g) - pos.u_center) > pos.tol_u:
                    ok = False; break
            if ok:
                rw.pairs = list(zip(range(len(positions)), groups))
                if self._match_pairs(rw) and self._spacing_ok(rw, rw.pairs, record=False):
                    self._spacing_ok(rw, rw.pairs)
                    rw.path = "positive"
                    return
                self._reset(rw)
        # ---- detailed path
        rw.path = "detailed"
        aligned, offset = align_with_offset([p.u_center for p in positions], [p.tol_u for p in positions], g_u,
                                            gate=tol.gate_factor, max_offset=tol.max_row_offset_u)
        rw.offset = offset
        rw.pairs = [(a.expected, groups[a.observed]) for a in aligned if a.expected is not None and a.observed is not None]
        for a in aligned:
            if a.expected is None:
                for m in groups[a.observed]:
                    rw.extra.append([m, None, []])
        self._match_pairs(rw)
        self._spacing_ok(rw, rw.pairs)

    def _positive_coverage(self, rw):
        """Positive matches require visible, in-image evidence at each expected position.

        Global visibility estimates are useful for absence decisions, but do not outweigh
        the actual geometry and readable observations of a complete row.
        """
        return (getattr(rw, "positive_frame", False) and rw.inspection_state in ("present", "empty")
                and all(m.obs.box and inside(m.obs.box, self.width, self.height) for m in rw.members))

    def _reset(self, rw):
        for e in rw.exp:
            e.state, e.member, e.status, e.du, e.dv, e.within, e.reasons = "open", None, None, None, None, None, []
        rw.extra = []

    def _match_pairs(self, rw: RowWork) -> bool:
        """Identity comparison inside aligned positions. Returns True when every item matched in tolerance."""
        all_ok = True
        positions = list(rw.sig_row.positions)
        by_pos = {}
        for e in rw.exp:
            by_pos.setdefault(e.pos.position_id, []).append(e)
        for gi, group in rw.pairs:
            pos = positions[gi]
            items = by_pos[pos.position_id]
            gu = sum(m.u for m in group) / len(group) - rw.offset
            pending = []
            for m in sorted(group, key=lambda m: (m.v, m.obs_id)):
                if not m.obs.reliable:
                    pending.append(m); continue
                e = next((x for x in items if x.state == "open" and normalize(x.ferrule.text) == normalize(m.obs.text)), None)
                if e is None:
                    pending.append(m); continue
                e.state, e.member = "matched", m
                # Inside a multi-capacity position the vertical order is not meaningful.
                e.du, e.dv = r6(abs(gu - pos.u_center)), r6(min(abs(m.v - f.v) for f in pos.ferrules))
                e.within = e.du <= pos.tol_u and e.dv <= pos.tol_v and rw.oriented
                e.reasons = [f"position_within_tolerance du={e.du}<= {pos.tol_u} dv={e.dv}<= {pos.tol_v}" if e.within
                             else f"position_deviation du={e.du} (tol {pos.tol_u}) dv={e.dv} (tol {pos.tol_v})",
                             "ocr_exact_match", f"association_{m.basis}"]
                if not e.within or m.duplicate or not self._positive_coverage(rw) or rw.blockers:
                    all_ok = False
            for m in pending:
                all_ok = False
                if not m.obs.reliable:
                    e = next((x for x in items if x.state == "open"), None)
                    if e is not None:
                        e.state, e.member = "consumed", m
                    rw.extra.append([m, "unreadable", [], e])
                else:
                    rw.extra.append([m, "mismatch", [], pos])
        if any(e.state != "matched" for e in rw.exp):
            all_ok = False
        return all_ok

    def _spacing_ok(self, rw: RowWork, pairs, record: bool = True) -> bool:
        positions = list(rw.sig_row.positions)
        matched = sorted(((gi, sum(m.u for m in g) / len(g)) for gi, g in pairs), key=lambda t: t[0])
        worst, ok = 0.0, True
        for (i, ui), (j, uj) in zip(matched, matched[1:]):
            if j != i + 1:
                continue
            exp_gap = positions[j].u_center - positions[i].u_center
            limit = positions[i].tol_gap_next or (self.tol.spacing_rel * exp_gap + self.tol.spacing_abs)
            dev = abs((uj - ui) - exp_gap)
            worst = max(worst, dev)
            if dev > limit:
                ok = False
        if record:
            rw.checks.append(WiringCheck(name="neighbour_spacing", passed=ok, observed=r6(worst)))
        return ok

    # ------------------------------------------------------------------ classification
    def _placement_reliable(self, rw, m, pos=None) -> bool:
        if m.duplicate or not self._positive_coverage(rw) or not rw.oriented or any(
                b[2] and m.obs.box and iou(b[2], m.obs.box) > 0 for b in rw.blockers):
            return False
        if pos is None:
            return m.basis == "phase2_accepted"
        return abs(m.u - rw.offset - pos.u_center) <= pos.tol_u and any(abs(m.v - f.v) <= pos.tol_v for f in pos.ferrules)

    def _classify_cross(self):
        exp_count = Counter(normalize(f.text) for d in self.sig.devices for p in d.positions() for f in p.ferrules)
        obs_count = Counter(normalize(m.obs.text) for rw in self.rows.values() for m in rw.members if m.obs.reliable)
        open_exp = {}
        for rw in self.rows.values():
            for e in rw.exp:
                if e.state == "open":
                    open_exp.setdefault(normalize(e.ferrule.text), []).append((rw, e))
        done = set()
        for rw in sorted(self.rows.values(), key=lambda r: r.key):
            for item in list(rw.extra):
                m, kind = item[0], item[1]
                if id(m) in done or kind != "mismatch" and kind is not None:
                    continue
                t = normalize(m.obs.text)
                if not m.obs.reliable or exp_count.get(t) != 1 or obs_count.get(t) != 1:
                    continue
                origin = [x for x in open_exp.get(t, []) if x[1].state == "open"]
                if len(origin) != 1:
                    continue
                rw2, e2 = origin[0]
                here_pos = item[3] if kind == "mismatch" else None
                e1 = None
                if here_pos is not None:
                    e1 = next((x for x in rw.exp if x.pos.position_id == here_pos.position_id and x.state == "open"), None)
                relation = ("position" if rw2 is rw else "row" if rw2.p.insp.obs_id == rw.p.insp.obs_id else "device")
                # Reciprocal exchange?
                back = None
                if e1 is not None:
                    for it2 in rw2.extra:
                        m2 = it2[0]
                        if (it2[1] == "mismatch" and it2[3] is not None and it2[3].position_id == e2.pos.position_id
                                and m2.obs.reliable and normalize(m2.obs.text) == normalize(e1.ferrule.text)
                                and exp_count.get(normalize(e1.ferrule.text)) == 1
                                and obs_count.get(normalize(m2.obs.text)) == 1 and id(m2) not in done):
                            back = it2
                            break
                if back is not None:
                    m2 = back[0]
                    ok = (self._placement_reliable(rw, m, here_pos) and self._placement_reliable(rw2, m2, e2.pos))
                    code = "SWAPPED_FERRULES" if ok else "SUSPECTED_FERRULE_DEVIATION"
                    fid = self.f.add(code, f"reciprocal_exchange_{relation}",
                                     f"Ferrules {e1.ferrule.text!r} and {e2.ferrule.text!r} are exchanged.",
                                     evidence=None if ok else "uncertain", row=rw.row, **self._ids(rw.p),
                                     slot_ids=[e1.pos.position_id, e2.pos.position_id],
                                     expected_value=f"{e1.ferrule.text} / {e2.ferrule.text}",
                                     observed_value=f"{m.obs.text} / {m2.obs.text}",
                                     expected_obs_ids=[e1.ferrule.obs_id, e2.ferrule.obs_id],
                                     observed_obs_ids=[m.obs_id, m2.obs_id], observed_box_px=m.obs.box,
                                     projected_expected_box_px=self._projection(rw, e1.pos),
                                     supporting_evidence={"relation": relation, "placements_reliable": ok,
                                                          "basis": "approved_observed_positions"})
                    for r_, ex, mm, it in ((rw, e1, m, item), (rw2, e2, m2, back)):
                        ex.state, ex.member, ex.status = "relocated", mm, code if ok else "UNCERTAIN"
                        ex.finding_ids.append(fid)
                        r_.extra.remove(it)
                        r_.finding_ids.append(fid)
                        done.add(id(mm))
                    continue
                ok = self._placement_reliable(rw, m, here_pos)
                # A verified terminal interval can establish a distinct physical position.
                if relation == "position":
                    ok = bool(ok and here_pos and here_pos.verified_terminal and e2.pos.verified_terminal and
                              here_pos.verified_terminal.start <= m.u - rw.offset <= here_pos.verified_terminal.end)
                code = {"position": "WRONG_TERMINAL_POSITION", "row": "FERRULE_WRONG_ROW",
                        "device": "FERRULE_WRONG_DEVICE"}[relation] if ok else "SUSPECTED_FERRULE_DEVIATION"
                terminal = e2.pos.verified_terminal
                fid = self.f.add(code, f"relocated_{relation}",
                                 f"Ferrule {m.obs.text!r} appears away from {e2.pos.position_id}. "
                                 + ("The connection is associated with another row or device." if ok
                                    else "Check the physical connection."),
                                 evidence=None if ok else "uncertain", row=rw.row, **self._ids(rw.p),
                                 slot_ids=[x for x in [here_pos.position_id if here_pos else None, e2.pos.position_id] if x],
                                 expected_value=e1.ferrule.text if e1 else None, observed_value=m.obs.text,
                                 expected_obs_ids=[e2.ferrule.obs_id, *([e1.ferrule.obs_id] if e1 else [])],
                                 observed_obs_ids=[m.obs_id], observed_box_px=m.obs.box,
                                 projected_expected_box_px=self._projection(rw2, e2.pos),
                                 supporting_evidence={"relation": relation, "expected_position": e2.pos.position_id,
                                                      "expected_device": rw2.sig_dev.device_key, "expected_row": rw2.row,
                                                      "position_basis": terminal.basis if terminal else "approved_observed_position",
                                                      "placement_reliable": ok})
                e2.state, e2.status = "relocated", "RELOCATED_ELSEWHERE"
                e2.finding_ids.append(fid)
                rw2.finding_ids.append(fid)
                if e1 is not None:
                    e1.state, e1.member, e1.status = "replaced", m, code if ok else "UNCERTAIN"
                    e1.finding_ids.append(fid)
                else:
                    item[1] = "relocated"
                    item[2].append(fid)
                    item.append(code if ok else "UNCERTAIN")
                if e1 is not None:
                    rw.extra.remove(item)
                rw.finding_ids.append(fid)
                done.add(id(m))

    def _resolve_remaining(self):
        for rw in sorted(self.rows.values(), key=lambda r: r.key):
            ids = self._ids(rw.p)
            for item in list(rw.extra):
                m, kind = item[0], item[1]
                if kind == "relocated":
                    continue
                if kind == "unreadable":
                    e = item[3]
                    code = "OCCLUSION" if m.obs.status == "occluded" else (
                        "CONFLICTING_VERIFICATION_EVIDENCE" if m.obs.conflict else "UNREADABLE_FERRULE_ID")
                    fid = self.f.add(code, m.obs.status if not m.obs.conflict else "verification_conflict",
                                     "Ferrule identity is not reliably readable.", evidence="uncertain", row=rw.row, **ids,
                                     slot_ids=[e.pos.position_id] if e else [], observed_obs_ids=[m.obs_id],
                                     observed_box_px=m.obs.box, expected_value=e.ferrule.text if e else None)
                    item[2].append(fid)
                    if e is not None:
                        e.status = "OCCLUSION" if code == "OCCLUSION" else "UNREADABLE_FERRULE_ID"
                        e.finding_ids.append(fid)
                    rw.finding_ids.append(fid)
                    item[1] = "reported"
                    item.append(e.status if e else "UNREADABLE_FERRULE_ID")
                    continue
                if kind == "mismatch":
                    pos = item[3]
                    e = next((x for x in rw.exp if x.pos.position_id == pos.position_id and x.state == "open"), None)
                    if e is not None:
                        ok = self._placement_reliable(rw, m, pos)
                        verdict = compare_text(e.ferrule.text, m.obs.text)
                        if verdict == "confusable" and not self.verified_ocr(m.obs_id, m.obs.text):
                            code, reason, evid = "OCR_CONFUSABLE", "ocr_confusable_characters", "uncertain"
                        elif ok:
                            code, reason, evid = "WRONG_FERRULE_ID", "identity_differs_at_matched_position", None
                        else:
                            code, reason, evid = "SUSPECTED_FERRULE_DEVIATION", "position_not_reliable", "uncertain"
                        fid = self.f.add(code, reason, f"Expected ferrule {e.ferrule.text!r}, observed {m.obs.text!r}.",
                                         evidence=evid, row=rw.row, **ids, slot_ids=[pos.position_id],
                                         expected_value=e.ferrule.text, observed_value=m.obs.text,
                                         expected_obs_ids=[e.ferrule.obs_id], observed_obs_ids=[m.obs_id],
                                         observed_box_px=m.obs.box, projected_expected_box_px=self._projection(rw, pos),
                                         supporting_evidence={"position_basis": pos.verified_terminal.basis if pos.verified_terminal
                                                              else "approved_observed_position"})
                        e.state, e.member, e.status = "replaced", m, code if code == "WRONG_FERRULE_ID" else (
                            "OCR_CONFUSABLE" if code == "OCR_CONFUSABLE" else "UNCERTAIN")
                        e.finding_ids.append(fid)
                        rw.finding_ids.append(fid)
                        rw.extra.remove(item)
                        continue
                self._extra(rw, item, ids)
            for e in rw.exp:
                if e.state == "open":
                    self._missing(rw, e, ids)
                elif e.state == "matched" and not e.within and self._displaced(rw, e):
                    pitch = self._pitch(rw, e.pos)
                    reliable = (self.images_verified and self._different_terminal(rw, e) and
                                sum(normalize(x.ferrule.text) == normalize(e.ferrule.text) for x in rw.exp) == 1)
                    fid = self.f.add("WRONG_TERMINAL_POSITION" if reliable else "SUSPECTED_FERRULE_DEVIATION",
                                     "position_beyond_tolerance",
                                     f"Ferrule {e.ferrule.text!r} appears away from its approved position. "
                                     "The physical connection is not inferred.",
                                     evidence=None if reliable else "uncertain", row=rw.row, **ids, slot_ids=[e.pos.position_id], expected_value=e.ferrule.text,
                                     observed_value=e.member.obs.text, expected_obs_ids=[e.ferrule.obs_id],
                                     observed_obs_ids=[e.member.obs_id], observed_box_px=e.member.obs.box,
                                     projected_expected_box_px=self._projection(rw, e.pos),
                                     supporting_evidence={"du": e.du, "dv": e.dv, "nearest_pitch_u": pitch,
                                                          "connection_verified": False,
                                                          "relocation_fraction": self.tol.relocation_fraction,
                                                          "position_basis": e.pos.verified_terminal.basis if e.pos.verified_terminal
                                                          else "approved_observed_position"})
                    e.status = "WRONG_TERMINAL_POSITION" if reliable else "POSITION_DEVIATION"
                    e.finding_ids.append(fid)
                    rw.finding_ids.append(fid)
                elif e.state == "matched" and not e.within:
                    reliable = (self.images_verified and self._different_terminal(rw, e) and self._positive_coverage(rw) and rw.oriented
                                and e.member.obs.reliable and not e.member.duplicate and not rw.blockers
                                and e.member.basis in ("phase2_accepted", "signature_constrained", "geometry_constrained")
                                and sum(normalize(x.ferrule.text) == normalize(e.ferrule.text) for x in rw.exp) == 1
                                and sum(normalize(x.obs.text) == normalize(e.ferrule.text) for x in rw.members) == 1)
                    fid = self.f.add("WRONG_TERMINAL_POSITION" if reliable else "SUSPECTED_FERRULE_DEVIATION", "position_beyond_tolerance",
                                     f"Ferrule {e.ferrule.text!r} is outside its validated position tolerance.",
                                     evidence=None if reliable else "uncertain", row=rw.row, **ids, slot_ids=[e.pos.position_id],
                                     expected_value=e.ferrule.text, observed_value=e.member.obs.text,
                                     observed_obs_ids=[e.member.obs_id], observed_box_px=e.member.obs.box,
                                     projected_expected_box_px=self._projection(rw, e.pos),
                                     supporting_evidence={"du": e.du, "dv": e.dv, "tol_u": e.pos.tol_u, "tol_v": e.pos.tol_v,
                                                          "orientation_consistent": rw.oriented})
                    e.status = "WRONG_TERMINAL_POSITION" if reliable else "POSITION_DEVIATION"
                    e.finding_ids.append(fid)
                    rw.finding_ids.append(fid)
                elif e.state == "matched" and e.member.duplicate:
                    fid = self.f.add("DUPLICATE_DETECTION", "overlapping_ferrule_detections",
                                     "Ferrule may be a duplicate detection.", evidence="uncertain", row=rw.row, **ids,
                                     slot_ids=[e.pos.position_id], observed_obs_ids=[e.member.obs_id],
                                     observed_box_px=e.member.obs.box)
                    e.status = "DUPLICATE_DETECTION"
                    e.finding_ids.append(fid)
                    rw.finding_ids.append(fid)
            spacing = next((c for c in rw.checks if c.name == "neighbour_spacing"), None)
            if spacing and spacing.passed is False and all(e.state == "matched" and e.within for e in rw.exp):
                fid = self.f.add("SUSPECTED_FERRULE_DEVIATION", "neighbour_spacing_beyond_tolerance",
                                 "Spacing between neighbouring ferrules differs from the approved arrangement.",
                                 evidence="uncertain", row=rw.row, **ids,
                                 slot_ids=[p.position_id for p in rw.sig_row.positions],
                                 supporting_evidence={"worst_spacing_deviation": spacing.observed})
                rw.finding_ids.append(fid)
            if not rw.coverage_ok:
                reason = ("row_not_visible" if rw.inspection_state not in ("present", "empty") else
                          "row_region_outside_image" if not rw.region_inside else "device_partially_visible_or_degraded")
                fid = self.f.add("INCOMPLETE_INSPECTION_COVERAGE", reason,
                                 f"The {rw.row} row of {rw.sig_dev.device_key} is not sufficiently visible.",
                                 evidence="uncertain", row=rw.row, **ids, projected_expected_box_px=rw.region,
                                 supporting_evidence={"inspection_row_state": rw.inspection_state,
                                                      "region_inside_image": rw.region_inside})
                rw.finding_ids.append(fid)
            elif not rw.oriented:
                fid = self.f.add("UNRELIABLE_ALIGNMENT", "orientation_inconsistent",
                                 "Device orientation is inconsistent with the crop alignment; positions are not confirmed.",
                                 evidence="uncertain", row=rw.row, **ids)
                rw.finding_ids.append(fid)
            for _, fid, _ in rw.blockers:
                rw.finding_ids.append(fid)

    def _pitch(self, rw, pos):
        gaps = [g for g in (pos.gap_prev, pos.gap_next) if g]
        return min(gaps) if gaps else None

    def _displaced(self, rw, e) -> bool:
        """Same identity, reliable placement apart from u, displaced beyond the neighbour midpoint."""
        pitch = self._pitch(rw, e.pos)
        m = e.member
        return (pitch is not None and e.du is not None and e.du >= self.tol.relocation_fraction * pitch
                and e.dv is not None and e.dv <= e.pos.tol_v and m.obs.reliable and m.basis == "phase2_accepted"
                and not m.duplicate and rw.coverage_ok and rw.oriented and not rw.blockers)

    def _different_terminal(self, rw, e) -> bool:
        """A sleeve offset alone cannot establish a different physical terminal."""
        if not e.member or not e.pos.verified_terminal:
            return False
        u = e.member.u - rw.offset
        own = e.pos.verified_terminal
        if own.start <= u <= own.end:
            return False
        model = self.model_by_obs[rw.p.ref.obs_id]
        candidates = [s for s in getattr(model, rw.row).slots if s.verification_status != "provisional"
                      and s.u_min <= u <= s.u_max]
        return len(candidates) == 1 and candidates[0].slot_id != own.slot_id

    def _extra(self, rw, item, ids):
        m = item[0]
        dup = m.duplicate
        distinct = not dup and m.basis in ("phase2_accepted", "signature_constrained", "geometry_constrained")
        confirm = (distinct and m.obs.reliable and self._positive_coverage(rw) and rw.oriented and not rw.blockers
                   and rw.sig_row.completeness in ("complete", "empty") and self.images_verified
                   and not any(abs(m.u - rw.offset - p.u_center) <= p.tol_u for p in rw.sig_row.positions))
        if dup:
            code, reason, evid = "DUPLICATE_DETECTION", "overlapping_ferrule_detections", "uncertain"
        elif confirm:
            code, reason, evid = "EXTRA_FERRULE", "unexpected_distinct_connection", None
        else:
            code, reason, evid = "SUSPECTED_EXTRA_FERRULE", ("row_coverage_or_association_insufficient"
                                                             if distinct else "association_not_accepted"), "uncertain"
        fid = self.f.add(code, reason, f"Ferrule {m.obs.text or 'unreadable'!r} is not part of the approved arrangement.",
                         evidence=evid, row=rw.row, **ids, observed_value=m.obs.text, observed_obs_ids=[m.obs_id],
                         observed_box_px=m.obs.box,
                         supporting_evidence={"u": r6(m.u), "v": r6(m.v), "approved_count": rw.sig_row.expected_count,
                                              "observed_count": len(rw.members)})
        item[1] = "reported"
        item[2].append(fid)
        item.append(code)
        rw.finding_ids.append(fid)

    def _missing(self, rw, e, ids):
        proj = self._projection(rw, e.pos)
        failed = []
        if not rw.coverage_ok:
            failed.append("row_coverage_insufficient")
        if not rw.oriented:
            failed.append("orientation_inconsistent")
        if not self.insp_complete:
            failed.append("inspection_coverage_incomplete")
        if not self.images_verified:
            failed.append("image_identity_unverified")
        if not inside(proj, self.width, self.height):
            failed.append("projected_area_outside_image")
        blocking = [b for b in rw.blockers if b[2] and proj and coverage(proj, b[2]) >= self.wcfg.absence.blocking_overlap]
        others = [m for r2 in self.rows.values() for m in r2.members
                  if m.obs.box and proj and coverage(proj, m.obs.box) >= self.wcfg.absence.blocking_overlap
                  and not any(x.member is m and x.state == "matched" and x.pos is not e.pos for x in r2.exp)]
        if blocking or others:
            failed.append("conflicting_or_unresolved_observations")
        evidence, why, dec = self._absence_decision("ferrule_position", e.pos.position_id, proj)
        if why:
            failed.append(why)
        common = dict(row=rw.row, **ids, slot_ids=[e.pos.position_id], expected_value=e.ferrule.text,
                      expected_obs_ids=[e.ferrule.obs_id], projected_expected_box_px=proj,
                      supporting_evidence={"failed_conditions": failed, "absence_evidence": evidence,
                                           "position_basis": e.pos.verified_terminal.basis if e.pos.verified_terminal
                                           else "approved_observed_position"})
        if not failed:
            fid = self.f.add("MISSING_FERRULE", f"absence_{evidence[0]}", f"Expected ferrule {e.ferrule.text!r} is missing.", **common)
            e.status = "MISSING_FERRULE"
        elif evidence is not None and "conflicting_or_unresolved_observations" in failed:
            fid = self.f.add("CONFLICTING_VERIFICATION_EVIDENCE", "absence_conflicts_with_observations",
                             "Absence evidence conflicts with unresolved observations.", evidence="uncertain", **common)
            e.status = "UNCERTAIN"
        else:
            fid = self._inconclusive("required_ferrule_not_observed",
                                     f"No ferrule observed for expected {e.ferrule.text!r}; absence is not confirmed.", **common)
            e.status = "SUSPECTED_MISSING_FERRULE"
        e.state = "missing"
        e.finding_ids.append(fid)
        rw.finding_ids.append(fid)

    # ------------------------------------------------------------------ outside observations
    def _outside_observations(self):
        comparable = {p.insp.obs_id: p for p in self.pairings if p.insp and self.comparable(p)}
        by_insp = {p.insp.obs_id: p for p in self.pairings if p.insp}
        reported = {u.obs_id for u in self.unmatched_obs}
        for a in sorted(self.assoc.values(), key=lambda a: a.obs_id):
            if a.obs_id in self.handled or a.obs_id in reported:
                continue
            o = self.effective(a.obs_id)
            if a.status in ACCEPTED_STATUSES:
                p = by_insp.get(a.selected_parent_device_id)
                fids = list(self.device_findings.get(self._dev_key(p), [])) if p else []
                self.unmatched_obs.append(UnmatchedObservation(obs_id=a.obs_id, inspection_device_obs_id=a.selected_parent_device_id,
                                                               row=a.selected_row, text=o.text, box_px=o.box,
                                                               reason="parent_device_not_compared", finding_ids=fids))
                continue
            related = {a.best_device_obs_id, a.provider_parent_device_id, *a.candidate_parent_device_ids} - {None}
            near_device = bool(related - set(comparable)) and any(d in by_insp for d in related)
            if self.wcfg.unassigned_outside_regions == "diagnostic" and not near_device:
                self.diagnostics.append(Diagnostic(code="OBSERVATION_OUTSIDE_INSPECTED_REGIONS",
                                                   message="An observation outside every inspected device row region was ignored.",
                                                   detail={"obs_id": a.obs_id, "text": o.text, "box_px": o.box,
                                                           "association_status": a.status.value}))
                self.unmatched_obs.append(UnmatchedObservation(obs_id=a.obs_id, row=a.best_row, text=o.text, box_px=o.box,
                                                               reason="outside_inspected_regions"))
                continue
            p = by_insp.get(a.best_device_obs_id) if a.best_device_obs_id else None
            fid = self.f.add("UNCERTAIN_FERRULE_ASSOCIATION", a.status.value,
                             "Ferrule ownership is not reliably established.", evidence="uncertain",
                             row=a.best_row or "global", **self._ids(p), observed_value=o.text, observed_obs_ids=[o.obs_id],
                             observed_box_px=o.box)
            if p is not None:
                self._attach(p, fid)
            self.unmatched_obs.append(UnmatchedObservation(obs_id=a.obs_id, inspection_device_obs_id=p.insp.obs_id if p else None,
                                                           row=a.best_row, text=o.text, box_px=o.box,
                                                           reason="association_not_accepted", finding_ids=[fid]))

    # ------------------------------------------------------------------ assembly
    def _row_result(self, rw: RowWork | None, srow, inspection_state=None) -> RowWiring:
        if rw is None:
            ferrules = [FerruleWiring(position_id=pos.position_id, expected_obs_id=f.obs_id, expected_text=f.text,
                                      expected_u=f.u, expected_v=f.v, tol_u=pos.tol_u, tol_v=pos.tol_v,
                                      status="NOT_COMPARED", verdict=Verdict.INCOMPLETE)
                        for pos in srow.positions for f in pos.ferrules]
            return RowWiring(row=srow.row, completeness_expected=srow.completeness, row_visibility_inspection=inspection_state,
                             expected_count=srow.expected_count, observed_count=0, expected_sequence=srow.sequence(),
                             observed_sequence=[], path="not_compared", terminal_basis=srow.terminal_basis,
                             status="NOT_COMPARED", verdict=Verdict.INCOMPLETE, ferrules=ferrules)
        ferrules = []
        for e in rw.exp:
            m = e.member
            status = e.status or ("MATCH" if e.state == "matched" else "UNCERTAIN")
            if status in ("DUPLICATE_DETECTION", "POSITION_DEVIATION"):
                status = "UNCERTAIN"
            fids = sorted(set(e.finding_ids))
            verdict = self._verdict(fids, status == "MATCH")
            ferrules.append(FerruleWiring(
                position_id=e.pos.position_id, expected_obs_id=e.ferrule.obs_id, expected_text=e.ferrule.text,
                observed_obs_id=m.obs_id if m else None, observed_text=m.obs.text if m else None,
                text_source=m.obs.source if m and m.obs.text else "none", ocr_reliable=m.obs.reliable if m else None,
                expected_u=e.ferrule.u, expected_v=e.ferrule.v, observed_u=r6(m.u) if m else None,
                observed_v=r6(m.v) if m else None, du=e.du, dv=e.dv, tol_u=e.pos.tol_u, tol_v=e.pos.tol_v,
                within_tolerance=e.within, association=m.obs.association if m else None,
                association_basis=m.basis if m else None, status=status, verdict=verdict,
                observed_box_px=m.obs.box if m else None,
                projected_expected_box_px=self._projection(rw, e.pos) if (m is None or status != "MATCH") else None,
                match_reasons=e.reasons if status == "MATCH" else [], finding_ids=fids))
        for item in rw.extra:
            m = item[0]
            if not self.f.operator_ids(item[2]):
                continue  # Unconfirmed surplus remains in technical diagnostics.
            status = item[-1] if isinstance(item[-1], str) and item[-1].isupper() else "UNCERTAIN"
            fids = sorted(set(item[2]))
            ferrules.append(FerruleWiring(observed_obs_id=m.obs_id, observed_text=m.obs.text,
                                          text_source=m.obs.source if m.obs.text else "none", ocr_reliable=m.obs.reliable,
                                          observed_u=r6(m.u), observed_v=r6(m.v), association=m.obs.association,
                                          association_basis=m.basis, status=status, verdict=self._verdict(fids, False),
                                          observed_box_px=m.obs.box, finding_ids=fids))
        fids = sorted(set(rw.finding_ids))
        cats = {self.f.category(i) for i in fids}
        spacing_ok = all(c.passed is not False for c in rw.checks if c.name == "neighbour_spacing")
        matched_members = [e.member for e in rw.exp if e.state == "matched" and e.member]
        conflicting = any(box and m.obs.box and iou(box, m.obs.box) >= self.cfg.ferrules.duplicate_iou
                          for _, _, box in rw.blockers for m in matched_members)
        all_match = (all(f.status == "MATCH" for f in ferrules) and len(matched_members) == rw.sig_row.expected_count
                     and spacing_ok and not conflicting and rw.sig_row.completeness != "unresolved")
        if rw.sig_row.completeness == "empty":
            all_match = all_match and not ferrules and rw.inspection_state == "empty" and rw.coverage_ok
            rw.checks.append(WiringCheck(name="empty_row_visible", passed=rw.inspection_state == "empty",
                                         observed=rw.inspection_state))
            if not rw.members and rw.inspection_state != "empty" and not fids:
                fid = self.f.add("INCOMPLETE_INSPECTION_COVERAGE", "empty_row_not_confirmed_visible",
                                 f"The approved empty {rw.row} row of {rw.sig_dev.device_key} is not confirmed visible and empty.",
                                 evidence="uncertain", row=rw.row, **self._ids(rw.p), projected_expected_box_px=rw.region)
                fids = [fid]; cats = {"incomplete"}
        if "defect" in cats:
            status = "MISMATCH"
        elif cats & {"incomplete", "error"} or not all_match or not self._positive_coverage(rw) or not rw.oriented:
            status = "INCOMPLETE"
        else:
            status = "MATCH"
        if status == "INCOMPLETE" and not cats & {"incomplete", "error"}:
            fid = self._inconclusive("row_not_fully_matched",
                                     f"The {rw.row} row of {rw.sig_dev.device_key} could not be reliably matched. "
                                     "Recapture or reprocess the affected crop.",
                                     row=rw.row, **self._ids(rw.p), projected_expected_box_px=rw.region)
            fids = sorted({*fids, fid})
        verdict = {"MATCH": Verdict.PASS, "MISMATCH": Verdict.FAIL}.get(status, Verdict.INCOMPLETE)
        public_ids = {f.observed_obs_id for f in ferrules if f.observed_obs_id}
        public_members = [m for m in rw.members if m.obs_id in public_ids]
        observed_seq = [m.obs.text if m.obs.reliable else None for m in sorted(public_members, key=lambda m: (m.u, m.obs_id))]
        return RowWiring(row=rw.row, completeness_expected=rw.sig_row.completeness, row_visibility_inspection=rw.inspection_state,
                         expected_count=rw.sig_row.expected_count, observed_count=len(public_members),
                         expected_sequence=rw.sig_row.sequence(), observed_sequence=observed_seq, path=rw.path,
                         row_offset_u=rw.offset, terminal_basis=rw.sig_row.terminal_basis, status=status, verdict=verdict,
                         checks=rw.checks, ferrules=ferrules, projected_region_px=rw.region, finding_ids=fids)

    def _assemble_v2(self):
        devices, wiring = [], []
        for p in self.pairings:
            key = self._dev_key(p)
            self._required_device_inconclusive(p, self.device_findings.get(key, []))
            model_dev = self.model_by_obs.get(p.ref.obs_id) if p.ref else None
            sd = self.sig_by_obs.get(p.ref.obs_id) if p.ref else None
            dev_fids = sorted(dict.fromkeys(self.device_findings.get(key, [])))
            if not p.ref and not self.f.operator_ids(dev_fids):
                self.diagnostics.append(Diagnostic(code="UNCONFIRMED_INSPECTION_DEVICE",
                    message="An unpaired inspection detection has no confirmed surplus evidence.",
                    detail={"obs_id": p.insp.obs_id, "reasons": p.reasons}))
                continue
            label = self.label_results.get(key) or LabelComparison(status="NOT_COMPARED", verdict=Verdict.INCOMPLETE)
            rows = []
            if sd is not None:
                state = self.insp_devices[p.insp.obs_id].rows if p.insp else None
                upper = self._row_result(self.rows.get((sd.device_key, "upper")), sd.upper,
                                         getattr(state, "upper", None) if state else None)
                lower = self._row_result(self.rows.get((sd.device_key, "lower")), sd.lower,
                                         getattr(state, "lower", None) if state else None)
                rows = [upper, lower]
                wiring.append(DeviceWiring(reference_device_key=sd.device_key, reference_device_obs_id=sd.device_obs_id,
                                           inspection_device_obs_id=p.insp.obs_id if p.insp else None, upper=upper, lower=lower))
            all_fids = dev_fids + label.finding_ids + [i for r in rows for i in r.finding_ids]
            passing = (self.comparable(p) and sd is not None and label.verdict == Verdict.PASS
                       and all(r.status == "MATCH" for r in rows))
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
                projected_expected_box_px=ibox(proj), label=label, upper=None, lower=None,
                verdict=self._verdict(all_fids, passing), finding_ids=dev_fids))
        order = {d.obs_id: k for k, d in enumerate(self.ref_devices.values())}
        iorder = {d.obs_id: k for k, d in enumerate(self.insp_devices.values())}
        devices.sort(key=lambda d: (0, order[d.reference_device_obs_id]) if d.reference_device_obs_id
                     else (1, iorder[d.inspection_device_obs_id]))
        wiring.sort(key=lambda w: order[w.reference_device_obs_id])
        public_keys = {(d.reference_device_obs_id, d.inspection_device_obs_id) for d in devices}
        correspondences = [DeviceCorrespondence(
            reference_device_obs_id=p.ref.obs_id if p.ref else None,
            reference_device_key=self.model_by_obs[p.ref.obs_id].reference_device_key if p.ref and p.ref.obs_id in self.model_by_obs else None,
            inspection_device_obs_id=p.insp.obs_id if p.insp else None, status=p.status, reliable=p.reliable, cost=p.cost,
            margin=p.margin, label_corroboration=p.label_corroboration, reasons=p.reasons) for p in self.pairings
            if (p.ref.obs_id if p.ref else None, p.insp.obs_id if p.insp else None) in public_keys]
        correspondences.sort(key=lambda c: (0, order[c.reference_device_obs_id]) if c.reference_device_obs_id
                             else (1, iorder[c.inspection_device_obs_id]))
        seen, unmatched = set(), []
        for u in sorted(self.unmatched_obs, key=lambda u: u.obs_id):
            if u.finding_ids and not self.f.operator_ids(u.finding_ids):
                continue
            if u.obs_id not in seen:
                seen.add(u.obs_id)
                unmatched.append(u.model_copy(update={"finding_ids": sorted(dict.fromkeys(u.finding_ids))}))
        self.diagnostics.extend(Diagnostic(code=f.code, message=f.message, detail=f.model_dump(mode="json"))
                                for f in self.f.diagnostics())
        diagnostics = sorted(self.diagnostics, key=lambda d: (d.code, str(d.detail.get("obs_id", ""))))
        return (self.f.clean_references(devices), correspondences, self.f.clean_references(unmatched),
                self.f.clean_references(self.f.sorted()), self.f.clean_references(wiring), diagnostics)
