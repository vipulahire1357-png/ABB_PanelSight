"""Deterministic Golden Reference comparison.

The vision model only provides observations. All decisions are made here, deterministically:
- Labels are compared after reference-controlled normalization only (no OCR "corrections").
- A missing detection is never treated as proof of physical absence -> REVIEW.
- Spatial order/proximity alone never proves terminal identity or connectivity: terminal assignment
  is only verified from a legible terminal marking (terminal_identity_basis=terminal_marking).
- Any unverifiable required relationship -> REVIEW. Technical failures -> ERROR, but confirmed
  mismatches already collected are kept (FAIL dominates).
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Optional

from ..domain.models import (Candidate, CandidateObservation, CheckResult, Evidence, ExecutionState, ImageRecord,
                             Issue, IssueCode, Roi, RoiType, Severity, Verdict)
from ..domain.reference import GoldenReference, Row
from ..imaging.coordinates import iou
from ..imaging.set_of_mark import order_boxes


@dataclass
class FailedCrop:
    crop_id: str
    image_id: str
    roi_ids: list[str]
    status: str
    issue_code: str
    error: str


@dataclass
class Evaluation:
    checks: list[CheckResult] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)
    verdict: Verdict = Verdict.REVIEW
    execution_state: ExecutionState = ExecutionState.COMPLETED
    release_authorized: bool = False
    reasons: list[str] = field(default_factory=list)


class _Ctx:
    def __init__(self):
        self.checks: list[CheckResult] = []
        self.issues: list[Issue] = []
        self._n = 0

    def check(self, check_type, result, issue_codes=(), **kw) -> CheckResult:
        self._n += 1
        c = CheckResult(check_id=f"chk_{self._n:03d}", check_type=check_type, result=result,
                        issue_codes=list(issue_codes), **kw)
        self.checks.append(c)
        return c

    def issue(self, code: IssueCode, severity: Severity, message: str, check: Optional[CheckResult] = None,
              evidence: Optional[list[Evidence]] = None) -> None:
        self.issues.append(Issue(code=code, severity=severity, message=message,
                                 check_id=check.check_id if check else None, evidence=evidence or []))


def _ev(o: Optional[CandidateObservation], cand: Optional[Candidate]) -> list[Evidence]:
    if o is None and cand is None:
        return []
    return [Evidence(image_id=cand.image_id if cand else None, crop_id=o.crop_id if o else None,
                     mark=o.mark if o else None, candidate_id=(cand.candidate_id if cand else o.candidate_id),
                     bbox_xyxy_px=cand.bbox_xyxy_px if cand else None)]


def evaluate(ref: GoldenReference, rois: list[Roi], candidates: list[Candidate],
             observations: list[CandidateObservation], failed_crops: list[FailedCrop],
             images: list[ImageRecord], app_mode: str, simulated: bool,
             cancelled: bool = False, any_success: bool = True) -> Evaluation:
    ctx = _Ctx()
    N = ref.normalize
    cand_by_id = {c.candidate_id: c for c in candidates}
    obs_by_cand: dict[str, list[CandidateObservation]] = defaultdict(list)
    for o in observations:
        obs_by_cand[o.candidate_id].append(o)
    failed_rois = {rid for f in failed_crops for rid in f.roi_ids}
    ready_rois = [r for r in rois if r.status == "ready"]

    # ---- 0. technical failures (ERROR, but never erase mismatches) ----
    for f in failed_crops:
        ctx.issue(IssueCode(f.issue_code) if f.issue_code in IssueCode.__members__ else IssueCode.PROVIDER_ERROR,
                  Severity.ERROR, f"Crop {f.crop_id} could not be verified ({f.status}): {f.error}",
                  evidence=[Evidence(image_id=f.image_id, crop_id=f.crop_id)])

    # ---- 1. reference approval ----
    if ref.is_approved:
        ctx.check("reference_approval", "MATCH", expected="approved", detected="approved")
    elif ref.is_demo and app_mode == "demo":
        c = ctx.check("reference_approval", "MATCH", expected="approved", detected="demo_unapproved")
        ctx.issue(IssueCode.REFERENCE_NOT_APPROVED, Severity.INFO,
                  "Demonstration reference (unapproved). Result is for demonstration only.", c)
    else:
        c = ctx.check("reference_approval", "REVIEW", [IssueCode.REFERENCE_NOT_APPROVED],
                      expected="approved", detected=ref.approval.status)
        ctx.issue(IssueCode.REFERENCE_NOT_APPROVED, Severity.REVIEW,
                  f"Reference {ref.reference_id} rev {ref.revision} is not approved ({ref.approval.status}).", c)

    # ---- 2. coverage ----
    for req in ref.required_coverage:
        present = [r for r in ready_rois if r.roi_type.value == req]
        if present:
            ctx.check("coverage", "MATCH", expected=req, detected=f"{len(present)} ROI(s)")
        else:
            c = ctx.check("coverage", "REVIEW", [IssueCode.INCOMPLETE_COVERAGE], expected=req, detected="none")
            ctx.issue(IssueCode.INCOMPLETE_COVERAGE, Severity.REVIEW,
                      f"Required coverage '{req}' has no ROI in any image.", c)

    # ---- 3. image quality ----
    for im in images:
        for w in (im.quality.warnings if im.quality else []):
            sev = Severity.REVIEW if w.startswith("LOW_RESOLUTION") else Severity.INFO
            ctx.issue(IssueCode.IMAGE_QUALITY, sev, f"{im.file_name}: {w}", evidence=[Evidence(image_id=im.image_id)])

    # ---- 4. device type and device ID ----
    def single_value_check(roi_type: RoiType, kind: str, expected: Optional[str], check_type: str,
                           mismatch_code: IssueCode, what: str):
        rlist = [r for r in ready_rois if r.roi_type == roi_type]
        if not rlist:
            return
        if expected is None:
            ctx.check(check_type, "NOT_EVALUATED", expected=None, detected=None)
            return
        cands = [c for c in candidates if c.kind == kind and c.roi_id in {r.roi_id for r in rlist}]
        obs = [(o, cand_by_id[o.candidate_id]) for c in cands for o in obs_by_cand.get(c.candidate_id, [])]
        if not obs:
            if all(r.roi_id in failed_rois for r in rlist):
                ctx.check(check_type, "NOT_EVALUATED", expected=expected, detected=None)
                return
            c = ctx.check(check_type, "REVIEW", [IssueCode.MISSING_DEVICE_EVIDENCE], expected=expected)
            ctx.issue(IssueCode.MISSING_DEVICE_EVIDENCE, Severity.REVIEW, f"No {what} observation available.", c)
            return
        readable = [(o, cd) for o, cd in obs if o.status == "READABLE"]
        values = {N(o.detected_label) for o, _ in readable}
        evid = [e for o, cd in obs for e in _ev(o, cd)]
        if len(values) > 1:
            c = ctx.check(check_type, "REVIEW", [IssueCode.CONFLICTING_OBSERVATIONS], expected=expected,
                          detected=" | ".join(sorted(values)), evidence=evid)
            ctx.issue(IssueCode.CONFLICTING_OBSERVATIONS, Severity.REVIEW,
                      f"Conflicting {what} readings: {sorted(values)}", c, evid)
        elif len(values) == 1:
            v = values.pop()
            if v == N(expected):
                ctx.check(check_type, "MATCH", expected=expected, detected=readable[0][0].detected_label, evidence=evid)
            else:
                c = ctx.check(check_type, "MISMATCH", [mismatch_code], expected=expected,
                              detected=readable[0][0].detected_label, evidence=evid)
                ctx.issue(mismatch_code, Severity.FAIL,
                          f"{what}: expected '{expected}', detected '{readable[0][0].detected_label}'.", c, evid)
        else:
            code = IssueCode.UNREADABLE_LABEL if any(o.status == "UNREADABLE" for o, _ in obs) \
                else IssueCode.MISSING_DEVICE_EVIDENCE
            c = ctx.check(check_type, "REVIEW", [code], expected=expected, detected=None, evidence=evid)
            ctx.issue(code, Severity.REVIEW, f"{what} could not be read.", c, evid)

    single_value_check(RoiType.DEVICE, "device", ref.device.type_marking, "device_type",
                       IssueCode.INCORRECT_DEVICE, "Device type marking")
    single_value_check(RoiType.DEVICE_ID, "device_id_label", ref.device.device_id_label, "device_id",
                       IssueCode.INCORRECT_DEVICE_ID, "Device ID")

    # ---- 5. terminal rows ----
    all_expected = {N(p.expected_ferrule): (r.row_id, p.position) for r in ref.rows for p in r.positions}
    row_obs_index: dict[str, tuple[CandidateObservation, Candidate]] = {}
    for row in ref.rows:
        _evaluate_row(ctx, ref, row, ready_rois, failed_rois, candidates, obs_by_cand, all_expected, row_obs_index)

    # ---- 6. supplementary ROIs: conflict detection only (never upgrades evidence) ----
    supp_ids = {r.roi_id for r in ready_rois if r.roi_type in (RoiType.SUSPECTED_MISMATCH, RoiType.GENERAL)}
    for c in candidates:
        if c.roi_id not in supp_ids:
            continue
        for o in obs_by_cand.get(c.candidate_id, []):
            if o.status != "READABLE":
                continue
            for cid, (ro, rc) in row_obs_index.items():
                if rc.image_id == c.image_id and iou(rc.bbox_xyxy_px, c.bbox_xyxy_px) >= 0.5:
                    evid = _ev(o, c) + _ev(ro, rc)
                    if ro.status == "READABLE" and N(ro.detected_label) != N(o.detected_label):
                        chk = ctx.check("conflict", "REVIEW", [IssueCode.CONFLICTING_OBSERVATIONS],
                                        expected=ro.detected_label, detected=o.detected_label, evidence=evid)
                        ctx.issue(IssueCode.CONFLICTING_OBSERVATIONS, Severity.REVIEW,
                                  f"Supplementary ROI reads '{o.detected_label}' but row crop reads "
                                  f"'{ro.detected_label}' for the same ferrule.", chk, evid)
                    else:
                        ctx.issue(IssueCode.SUPPLEMENTARY_OBSERVATION, Severity.INFO,
                                  f"Supplementary ROI observation '{o.detected_label}' recorded.", evidence=evid)

    if simulated:
        ctx.issue(IssueCode.SIMULATED_RESULT, Severity.INFO,
                  "Observations were produced by the SIMULATED mock provider. Not valid for release.")

    return _decide(ctx, ref, app_mode, simulated, failed_crops, cancelled, any_success)


def _evaluate_row(ctx: _Ctx, ref: GoldenReference, row: Row, ready_rois, failed_rois, candidates, obs_by_cand,
                  all_expected, row_obs_index) -> None:
    N = ref.normalize
    rlist = [r for r in ready_rois if r.roi_type.value == row.roi_type]
    if not rlist:
        return  # coverage issue already raised
    usable = [r for r in rlist if r.roi_id not in failed_rois]
    if not usable:
        for p in row.positions:
            ctx.check("ferrule_label", "NOT_EVALUATED", row_id=row.row_id, position=p.position,
                      terminal_id=p.terminal_id, expected=p.expected_ferrule)
        return
    sequences: list[list[tuple[CandidateObservation, Candidate]]] = []
    for r in usable:
        cands = [c for c in candidates if c.roi_id == r.roi_id and c.kind == "ferrule"]
        order = order_boxes([(c.candidate_id, c.bbox_xyxy_px) for c in cands], row.reading_order)
        by_id = {c.candidate_id: c for c in cands}
        seq = []
        for cid in order:
            olist = obs_by_cand.get(cid, [])
            if not olist:
                continue
            o = olist[0]
            if o.status == "NOT_A_FERRULE":
                ctx.issue(IssueCode.NOT_A_FERRULE, Severity.INFO,
                          f"Candidate {cid} reported as not a ferrule; excluded.", evidence=_ev(o, by_id[cid]))
                continue
            seq.append((o, by_id[cid]))
            row_obs_index[cid] = (o, by_id[cid])
        sequences.append(seq)

    n = len(row.positions)
    exact = [s for s in sequences if len(s) == n]
    if exact:
        fused: list[Optional[tuple]] = []
        for i in range(n):
            entries = [s[i] for s in exact]
            readable = [e for e in entries if e[0].status == "READABLE"]
            vals = {N(e[0].detected_label) for e in readable}
            if len(vals) > 1:
                evid = [x for e in readable for x in _ev(*e)]
                chk = ctx.check("conflict", "REVIEW", [IssueCode.CONFLICTING_OBSERVATIONS], row_id=row.row_id,
                                position=i + 1, detected=" | ".join(sorted(vals)), evidence=evid)
                ctx.issue(IssueCode.CONFLICTING_OBSERVATIONS, Severity.REVIEW,
                          f"Row {row.row_id} position {i + 1}: conflicting readings {sorted(vals)}.", chk, evid)
                fused.append(None)
            else:
                fused.append(readable[0] if readable else entries[0])
        _positional(ctx, ref, row, fused, all_expected)
        for s in sequences:
            if len(s) != n:
                c = ctx.check("count", "REVIEW", [IssueCode.CANDIDATE_COUNT_MISMATCH], row_id=row.row_id,
                              expected=str(n), detected=str(len(s)))
                ctx.issue(IssueCode.CANDIDATE_COUNT_MISMATCH, Severity.REVIEW,
                          f"Row {row.row_id}: one ROI shows {len(s)} candidates, expected {n}.", c)
    else:
        best = max(sequences, key=len)
        _set_based(ctx, ref, row, best, all_expected)


def _positional(ctx: _Ctx, ref: GoldenReference, row: Row, fused, all_expected) -> None:
    N = ref.normalize
    row_expected = {N(p.expected_ferrule): p for p in row.positions}
    term_map = {N(p.terminal_id): p for p in row.positions if p.terminal_id}
    detected_seq: list[Optional[str]] = []
    for p, entry in zip(row.positions, fused):
        o, cand = entry if entry else (None, None)
        evid = _ev(o, cand)
        base = dict(row_id=row.row_id, position=p.position, terminal_id=p.terminal_id,
                    expected=p.expected_ferrule, evidence=evid)
        if entry is None:
            detected_seq.append(None)
            ctx.check("ferrule_label", "REVIEW", [IssueCode.CONFLICTING_OBSERVATIONS], detected=None, **base)
            continue
        if o.status != "READABLE":
            detected_seq.append(None)
            code = IssueCode.UNREADABLE_LABEL if o.status == "UNREADABLE" else IssueCode.MISSING_FERRULE_EVIDENCE
            c = ctx.check("ferrule_label", "REVIEW", [code], detected=None, **base)
            ctx.issue(code, Severity.REVIEW, f"Row {row.row_id} position {p.position}: label "
                      f"{'unreadable (' + (o.issue or 'unknown') + ')' if code == IssueCode.UNREADABLE_LABEL else 'not visible'}"
                      f"; expected '{p.expected_ferrule}'.", c, evid)
        else:
            d = N(o.detected_label)
            detected_seq.append(d)
            if d == N(p.expected_ferrule):
                ctx.check("ferrule_label", "MATCH", detected=o.detected_label, **base)
            else:
                if d in all_expected:
                    rid, pos = all_expected[d]
                    code = IssueCode.INCORRECT_POSITION
                    msg = (f"Row {row.row_id} position {p.position}: found '{o.detected_label}', which belongs to "
                           f"row {rid} position {pos}; expected '{p.expected_ferrule}'.")
                else:
                    code = IssueCode.INCORRECT_FERRULE
                    msg = f"Row {row.row_id} position {p.position}: expected '{p.expected_ferrule}', detected '{o.detected_label}'."
                c = ctx.check("ferrule_label", "MISMATCH", [code], detected=o.detected_label, **base)
                ctx.issue(code, Severity.FAIL, msg, c, evid)
        # terminal assignment / position (only from legible terminal markings)
        if "terminal_assignment" in row.required_checks:
            t = N(o.terminal_label) if o.terminal_label else None
            if o.status != "READABLE" or not t:
                c = ctx.check("terminal_assignment", "REVIEW", [IssueCode.TERMINAL_UNVERIFIED],
                              detected=o.terminal_label, **{**base, "expected": p.terminal_id})
                ctx.issue(IssueCode.TERMINAL_UNVERIFIED, Severity.REVIEW,
                          f"Row {row.row_id} position {p.position}: terminal assignment cannot be verified "
                          f"(terminal marking or ferrule label not legible).", c, evid)
            else:
                d = N(o.detected_label)
                expected_for_t = N(term_map[t].expected_ferrule) if t in term_map else None
                if t != N(p.terminal_id):
                    c = ctx.check("position", "MISMATCH", [IssueCode.INCORRECT_POSITION], detected=o.terminal_label,
                                  **{**base, "expected": p.terminal_id})
                    ctx.issue(IssueCode.INCORRECT_POSITION, Severity.FAIL,
                              f"Row {row.row_id} position {p.position}: terminal marking '{o.terminal_label}' found "
                              f"where '{p.terminal_id}' is expected.", c, evid)
                if expected_for_t is not None and d == expected_for_t:
                    ctx.check("terminal_assignment", "MATCH", detected=f"{o.terminal_label} <- {o.detected_label}",
                              **{**base, "expected": f"{p.terminal_id} <- {p.expected_ferrule}"})
                else:
                    c = ctx.check("terminal_assignment", "MISMATCH", [IssueCode.INCORRECT_TERMINAL_ASSIGNMENT],
                                  detected=f"{o.terminal_label} <- {o.detected_label}",
                                  **{**base, "expected": f"{p.terminal_id} <- {p.expected_ferrule}"})
                    ctx.issue(IssueCode.INCORRECT_TERMINAL_ASSIGNMENT, Severity.FAIL,
                              f"Terminal '{o.terminal_label}' carries ferrule '{o.detected_label}'; reference requires "
                              f"'{term_map[t].expected_ferrule if t in term_map else 'no such terminal'}'.", c, evid)
        if "orientation" in row.required_checks:
            if o.status != "READABLE" or o.orientation == "UNKNOWN":
                c = ctx.check("orientation", "REVIEW", [IssueCode.ORIENTATION_UNVERIFIED], detected=o.orientation,
                              **{**base, "expected": row.expected_orientation})
                ctx.issue(IssueCode.ORIENTATION_UNVERIFIED, Severity.REVIEW,
                          f"Row {row.row_id} position {p.position}: orientation not verifiable.", c, evid)
            elif o.orientation == row.expected_orientation:
                ctx.check("orientation", "MATCH", detected=o.orientation, **{**base, "expected": row.expected_orientation})
            else:
                c = ctx.check("orientation", "MISMATCH", [IssueCode.INCORRECT_ORIENTATION], detected=o.orientation,
                              **{**base, "expected": row.expected_orientation})
                ctx.issue(IssueCode.INCORRECT_ORIENTATION, Severity.FAIL,
                          f"Row {row.row_id} position {p.position}: orientation {o.orientation}, expected "
                          f"{row.expected_orientation}.", c, evid)
    # duplicates
    counts = Counter(d for d in detected_seq if d)
    for lbl, k in counts.items():
        if k > 1:
            c = ctx.check("ferrule_label", "MISMATCH", [IssueCode.DUPLICATE_FERRULE], row_id=row.row_id,
                          detected=lbl, expected="unique")
            ctx.issue(IssueCode.DUPLICATE_FERRULE, Severity.FAIL, f"Row {row.row_id}: label '{lbl}' appears {k} times.", c)
    # sequence
    if "sequence" in row.required_checks:
        exp = [N(p.expected_ferrule) for p in row.positions]
        if all(detected_seq):
            if detected_seq == exp:
                ctx.check("sequence", "MATCH", row_id=row.row_id, expected=" > ".join(exp), detected=" > ".join(detected_seq))
            elif sorted(detected_seq) == sorted(exp):
                c = ctx.check("sequence", "MISMATCH", [IssueCode.INCORRECT_SEQUENCE], row_id=row.row_id,
                              expected=" > ".join(exp), detected=" > ".join(detected_seq))
                ctx.issue(IssueCode.INCORRECT_SEQUENCE, Severity.FAIL,
                          f"Row {row.row_id}: correct ferrules in wrong physical order ({row.reading_order}).", c)
            else:
                ctx.check("sequence", "MISMATCH", [IssueCode.INCORRECT_FERRULE], row_id=row.row_id,
                          expected=" > ".join(exp), detected=" > ".join(detected_seq))
        else:
            wrong_place = any(d and d != e and d in set(exp) for d, e in zip(detected_seq, exp))
            if wrong_place:
                ctx.check("sequence", "MISMATCH", [IssueCode.INCORRECT_SEQUENCE], row_id=row.row_id,
                          expected=" > ".join(exp), detected=" > ".join(d or "?" for d in detected_seq))
                c = ctx.checks[-1]
                ctx.issue(IssueCode.INCORRECT_SEQUENCE, Severity.FAIL,
                          f"Row {row.row_id}: a legible ferrule is at the wrong position.", c)
            else:
                c = ctx.check("sequence", "REVIEW", [IssueCode.SEQUENCE_UNVERIFIED], row_id=row.row_id,
                              expected=" > ".join(exp), detected=" > ".join(d or "?" for d in detected_seq))
                ctx.issue(IssueCode.SEQUENCE_UNVERIFIED, Severity.REVIEW,
                          f"Row {row.row_id}: sequence cannot be fully verified (unreadable positions).", c)


def _set_based(ctx: _Ctx, ref: GoldenReference, row: Row, seq, all_expected) -> None:
    N = ref.normalize
    n = len(row.positions)
    c = ctx.check("count", "REVIEW", [IssueCode.CANDIDATE_COUNT_MISMATCH], row_id=row.row_id,
                  expected=str(n), detected=str(len(seq)))
    ctx.issue(IssueCode.CANDIDATE_COUNT_MISMATCH, Severity.REVIEW,
              f"Row {row.row_id}: {len(seq)} ferrule candidates found, {n} expected. Positional checks not possible; "
              f"a missing detection is not proof of absence.", c)
    exp = {N(p.expected_ferrule): p for p in row.positions}
    readable = [(o, cd) for o, cd in seq if o.status == "READABLE"]
    seen = Counter(N(o.detected_label) for o, _ in readable)
    for o, cd in readable:
        d = N(o.detected_label)
        if d not in exp:
            code = IssueCode.EXTRA_FERRULE if len(seq) > n else IssueCode.INCORRECT_FERRULE
            chk = ctx.check("ferrule_label", "MISMATCH", [code], row_id=row.row_id, detected=o.detected_label,
                            evidence=_ev(o, cd))
            ctx.issue(code, Severity.FAIL, f"Row {row.row_id}: unexpected ferrule '{o.detected_label}'.", chk, _ev(o, cd))
    for lbl, k in seen.items():
        if k > 1:
            chk = ctx.check("ferrule_label", "MISMATCH", [IssueCode.DUPLICATE_FERRULE], row_id=row.row_id, detected=lbl)
            ctx.issue(IssueCode.DUPLICATE_FERRULE, Severity.FAIL, f"Row {row.row_id}: '{lbl}' appears {k} times.", chk)
    unreadable = sum(1 for o, _ in seq if o.status != "READABLE")
    for p in row.positions:
        e = N(p.expected_ferrule)
        if e in seen:
            ctx.check("ferrule_label", "REVIEW", [IssueCode.CANDIDATE_COUNT_MISMATCH], row_id=row.row_id,
                      position=p.position, terminal_id=p.terminal_id, expected=p.expected_ferrule,
                      detected=f"{p.expected_ferrule} (present, position unverified)")
        else:
            code = IssueCode.UNREADABLE_LABEL if unreadable else IssueCode.MISSING_FERRULE_EVIDENCE
            chk = ctx.check("ferrule_label", "REVIEW", [code], row_id=row.row_id, position=p.position,
                            terminal_id=p.terminal_id, expected=p.expected_ferrule, detected=None)
            ctx.issue(code, Severity.REVIEW, f"Row {row.row_id}: no legible evidence of '{p.expected_ferrule}'.", chk)
    if "sequence" in row.required_checks:
        chk = ctx.check("sequence", "REVIEW", [IssueCode.SEQUENCE_UNVERIFIED], row_id=row.row_id)
        ctx.issue(IssueCode.SEQUENCE_UNVERIFIED, Severity.REVIEW, f"Row {row.row_id}: sequence not verifiable.", chk)


def _decide(ctx: _Ctx, ref: GoldenReference, app_mode: str, simulated: bool, failed_crops, cancelled: bool,
            any_success: bool) -> Evaluation:
    ev = Evaluation(checks=ctx.checks, issues=ctx.issues)
    sev = Counter(i.severity for i in ctx.issues)
    if cancelled:
        ev.execution_state = ExecutionState.CANCELLED
    elif failed_crops:
        ev.execution_state = ExecutionState.COMPLETED_WITH_ERRORS if any_success else ExecutionState.FAILED
    reasons: list[str] = []
    if sev[Severity.FAIL]:
        ev.verdict = Verdict.FAIL
        reasons.append(f"{sev[Severity.FAIL]} verified mismatch(es).")
        if sev[Severity.ERROR]:
            reasons.append(f"{sev[Severity.ERROR]} technical error(s) also occurred; inspection incomplete.")
    elif sev[Severity.ERROR] or cancelled:
        ev.verdict = Verdict.ERROR
        reasons.append("Technical failure or cancellation prevented complete inspection.")
    elif sev[Severity.REVIEW]:
        ev.verdict = Verdict.REVIEW
        reasons.append(f"{sev[Severity.REVIEW]} item(s) need human review (unreadable, missing, ambiguous or unverified).")
    else:
        # fail-closed PASS gate
        positions = {(r.row_id, p.position) for r in ref.rows for p in r.positions}
        matched = {(c.row_id, c.position) for c in ctx.checks if c.check_type == "ferrule_label" and c.result == "MATCH"}
        not_ok = [c for c in ctx.checks if c.result in ("REVIEW", "NOT_EVALUATED")
                  and not (c.check_type in ("device_type",) and c.result == "NOT_EVALUATED" and ref.device.type_marking is None)]
        if positions <= matched and not not_ok:
            ev.verdict = Verdict.PASS
            reasons.append("All required checks matched the Golden Reference with complete coverage.")
        else:
            ev.verdict = Verdict.REVIEW
            reasons.append("Not every required position has verified matching evidence (fail-closed).")
    ev.release_authorized = (ev.verdict == Verdict.PASS and ref.is_approved and not simulated and app_mode == "production")
    if ev.verdict == Verdict.PASS and not ev.release_authorized:
        why = []
        if simulated:
            why.append("simulated provider")
        if not ref.is_approved:
            why.append("unapproved reference")
        if app_mode != "production":
            why.append(f"{app_mode} mode")
        reasons.append("PASS is NOT a release authorization: " + ", ".join(why) + ".")
    ev.reasons = reasons
    return ev
