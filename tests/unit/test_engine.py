import pytest

from panelsight.domain.models import Candidate, CandidateObservation, ImageRecord, Roi, RoiType, Verdict
from panelsight.domain.reference import GoldenReference
from panelsight.inspection.engine import FailedCrop, evaluate

UPPER_X = [1000, 800, 600]           # right_to_left => position 1 is rightmost
LOWER_X = [1100, 900, 700, 500]
UP = [("L1", "-BAR1-L1"), ("L2", "-BAR1-L2"), ("L3", "-BAR1-L3")]
LOW = ["-BAR1-15", "-BAR1-18", "-BAR1-14", "-BAR1-11"]


def build(upper=None, lower=None, device="VMR", devid="-BAR1", image_id="image_001", roi_prefix="",
          skip=()):
    """Return rois, candidates, observations for one image. upper: list of (terminal, label, status, orientation)."""
    upper = upper if upper is not None else [(t, l, "READABLE", "UPRIGHT") for t, l in UP]
    lower = lower if lower is not None else [(l, "READABLE") for l in LOW]
    rois, cands, obs = [], [], []
    rid = lambda n: f"{roi_prefix}roi_{n}"  # noqa: E731
    if "device" not in skip:
        rois.append(Roi(roi_id=rid(1), source_image_id=image_id, roi_type=RoiType.DEVICE, bbox_xyxy_px=[300, 140, 1300, 1060]))
        cands.append(Candidate(candidate_id=f"{roi_prefix}dev", image_id=image_id, roi_id=rid(1), kind="device",
                               bbox_xyxy_px=[300, 140, 1300, 1060], source="roi"))
        obs.append(CandidateObservation(candidate_id=f"{roi_prefix}dev", crop_id="c1", mark=1, status="READABLE",
                                        detected_label=device, terminal_label=None, orientation="UPRIGHT", issue=None))
    if "device_id" not in skip:
        rois.append(Roi(roi_id=rid(2), source_image_id=image_id, roi_type=RoiType.DEVICE_ID, bbox_xyxy_px=[680, 155, 920, 245]))
        cands.append(Candidate(candidate_id=f"{roi_prefix}id", image_id=image_id, roi_id=rid(2), kind="device_id_label",
                               bbox_xyxy_px=[680, 155, 920, 245], source="roi"))
        obs.append(CandidateObservation(candidate_id=f"{roi_prefix}id", crop_id="c2", mark=1, status="READABLE",
                                        detected_label=devid, terminal_label=None, orientation="UPRIGHT", issue=None))
    if "upper" not in skip:
        rois.append(Roi(roi_id=rid(3), source_image_id=image_id, roi_type=RoiType.UPPER_TERMINAL_ROW, bbox_xyxy_px=[480, 290, 1120, 450]))
        for k, (term, label, status, orient) in enumerate(upper):
            cid = f"{roi_prefix}u{k}"
            x = UPPER_X[k] if k < 3 else 400 - 200 * (k - 3)
            cands.append(Candidate(candidate_id=cid, image_id=image_id, roi_id=rid(3), kind="ferrule",
                                   bbox_xyxy_px=[x - 75, 380, x + 75, 420], source="opencv"))
            ok = status == "READABLE"
            obs.append(CandidateObservation(candidate_id=cid, crop_id="c3", mark=k + 1, status=status,
                                            detected_label=label if ok else None, terminal_label=term,
                                            orientation=orient, issue=None if ok else "GLARE"))
    if "lower" not in skip:
        rois.append(Roi(roi_id=rid(4), source_image_id=image_id, roi_type=RoiType.LOWER_TERMINAL_ROW, bbox_xyxy_px=[380, 710, 1220, 870]))
        for k, (label, status) in enumerate(lower):
            cid = f"{roi_prefix}l{k}"
            x = LOWER_X[k] if k < 4 else 300
            cands.append(Candidate(candidate_id=cid, image_id=image_id, roi_id=rid(4), kind="ferrule",
                                   bbox_xyxy_px=[x - 75, 800, x + 75, 840], source="opencv"))
            ok = status == "READABLE"
            obs.append(CandidateObservation(candidate_id=cid, crop_id="c4", mark=k + 1, status=status,
                                            detected_label=label if ok else None, terminal_label=None,
                                            orientation="UPRIGHT", issue=None if ok else "GLARE"))
    return rois, cands, obs


IMG = [ImageRecord(image_id="image_001", file_name="a.png", source_path="a.png", sha256="0" * 64, width_px=1600, height_px=1200)]


def run(ref, rois, cands, obs, failed=(), mode="demo", simulated=True, **kw):
    return evaluate(ref, rois, cands, obs, list(failed), IMG, mode, simulated, **kw)


def codes(ev, severity=None):
    return {i.code.value for i in ev.issues if severity is None or i.severity.value == severity}


def test_all_matching_is_pass_but_not_release(ref):
    ev = run(ref, *build())
    assert ev.verdict == Verdict.PASS and not ev.release_authorized
    assert any("NOT a release authorization" in r for r in ev.reasons)


def test_release_only_in_production_with_approved_ref_and_real_provider(approved_ref_dict):
    ref = GoldenReference.model_validate(approved_ref_dict)
    assert run(ref, *build(), mode="production", simulated=False).release_authorized
    assert not run(ref, *build(), mode="production", simulated=True).release_authorized
    assert not run(ref, *build(), mode="development", simulated=False).release_authorized


def test_unapproved_reference_outside_demo_is_review(ref):
    ev = run(ref, *build(), mode="development", simulated=False)
    assert ev.verdict == Verdict.REVIEW and "REFERENCE_NOT_APPROVED" in codes(ev, "REVIEW")


def test_incorrect_ferrule_fails(ref):
    low = [(l, "READABLE") for l in LOW]
    low[1] = ("-BAR1-99", "READABLE")
    ev = run(ref, *build(lower=low))
    assert ev.verdict == Verdict.FAIL and "INCORRECT_FERRULE" in codes(ev, "FAIL")


def test_incorrect_terminal_assignment_fails(ref):
    up = [("L1", "-BAR1-L1", "READABLE", "UPRIGHT"), ("L2", "-BAR1-L3", "READABLE", "UPRIGHT"),
          ("L3", "-BAR1-L2", "READABLE", "UPRIGHT")]
    ev = run(ref, *build(upper=up))
    assert ev.verdict == Verdict.FAIL
    assert {"INCORRECT_TERMINAL_ASSIGNMENT", "INCORRECT_SEQUENCE"} <= codes(ev, "FAIL")


def test_terminal_marking_at_wrong_position_fails(ref):
    up = [("L2", "-BAR1-L2", "READABLE", "UPRIGHT"), ("L1", "-BAR1-L1", "READABLE", "UPRIGHT"),
          ("L3", "-BAR1-L3", "READABLE", "UPRIGHT")]
    ev = run(ref, *build(upper=up))
    assert ev.verdict == Verdict.FAIL and "INCORRECT_POSITION" in codes(ev, "FAIL")


def test_unverifiable_terminal_is_review(ref):
    up = [(None, l, "READABLE", "UPRIGHT") for _, l in UP]
    ev = run(ref, *build(upper=up))
    assert ev.verdict == Verdict.REVIEW and "TERMINAL_UNVERIFIED" in codes(ev, "REVIEW")


def test_unreadable_label_is_review(ref):
    low = [(l, "READABLE") for l in LOW]
    low[2] = (None, "UNREADABLE")
    ev = run(ref, *build(lower=low))
    assert ev.verdict == Verdict.REVIEW and "UNREADABLE_LABEL" in codes(ev, "REVIEW")


def test_missing_coverage_is_review(ref):
    ev = run(ref, *build(skip=("lower",)))
    assert ev.verdict == Verdict.REVIEW and "INCOMPLETE_COVERAGE" in codes(ev, "REVIEW")


def test_missing_detection_is_review_not_fail(ref):
    ev = run(ref, *build(lower=[(l, "READABLE") for l in LOW[:3]]))
    assert ev.verdict == Verdict.REVIEW
    assert {"CANDIDATE_COUNT_MISMATCH", "MISSING_FERRULE_EVIDENCE"} <= codes(ev, "REVIEW")


def test_extra_readable_ferrule_fails(ref):
    ev = run(ref, *build(lower=[(l, "READABLE") for l in LOW] + [("-BAR1-77", "READABLE")]))
    assert ev.verdict == Verdict.FAIL and "EXTRA_FERRULE" in codes(ev, "FAIL")


def test_duplicate_label_fails(ref):
    ev = run(ref, *build(lower=[("-BAR1-15", "READABLE"), ("-BAR1-15", "READABLE"), ("-BAR1-14", "READABLE"),
                                ("-BAR1-11", "READABLE")]))
    assert ev.verdict == Verdict.FAIL and "DUPLICATE_FERRULE" in codes(ev, "FAIL")


def test_wrong_orientation_fails_unknown_reviews(ref):
    up = [(t, l, "READABLE", "UPRIGHT") for t, l in UP]
    up[0] = ("L1", "-BAR1-L1", "READABLE", "ROTATED_180")
    assert "INCORRECT_ORIENTATION" in codes(run(ref, *build(upper=up)), "FAIL")
    up[0] = ("L1", "-BAR1-L1", "READABLE", "UNKNOWN")
    ev = run(ref, *build(upper=up))
    assert ev.verdict == Verdict.REVIEW and "ORIENTATION_UNVERIFIED" in codes(ev)


def test_wrong_device_and_id(ref):
    assert "INCORRECT_DEVICE" in codes(run(ref, *build(device="ABC")), "FAIL")
    assert "INCORRECT_DEVICE_ID" in codes(run(ref, *build(devid="-BAR9")), "FAIL")


def test_conflicting_observations_across_images(ref):
    r1, c1, o1 = build()
    low = [(l, "READABLE") for l in LOW]
    low[0] = ("-BAR1-16", "READABLE")
    r2, c2, o2 = build(lower=low, image_id="image_001", roi_prefix="b_", skip=("device", "device_id", "upper"))
    ev = run(ref, r1 + r2, c1 + c2, o1 + o2)
    assert ev.verdict == Verdict.REVIEW and "CONFLICTING_OBSERVATIONS" in codes(ev, "REVIEW")


def test_multi_image_fusion_fills_unreadable(ref):
    low = [(l, "READABLE") for l in LOW]
    low[2] = (None, "UNREADABLE")
    r1, c1, o1 = build(lower=low)
    r2, c2, o2 = build(roi_prefix="b_", skip=("device", "device_id", "upper"))
    assert run(ref, r1 + r2, c1 + c2, o1 + o2).verdict == Verdict.PASS


def test_technical_error_does_not_erase_confirmed_mismatch(ref):
    rois, cands, obs = build(devid="-BAR9")
    obs = [o for o in obs if not o.candidate_id.startswith("l")]
    failed = [FailedCrop("c4", "image_001", ["roi_4"], "FAILED", "PROVIDER_ERROR", "HTTP 503")]
    ev = run(ref, rois, cands, obs, failed)
    assert ev.verdict == Verdict.FAIL and "PROVIDER_ERROR" in codes(ev, "ERROR")
    assert ev.execution_state.value == "COMPLETED_WITH_ERRORS"


def test_technical_error_alone_is_error_never_pass(ref):
    rois, cands, obs = build()
    obs = [o for o in obs if not o.candidate_id.startswith("l")]
    failed = [FailedCrop("c4", "image_001", ["roi_4"], "TIMEOUT", "REQUEST_TIMEOUT", "timeout")]
    ev = run(ref, rois, cands, obs, failed)
    assert ev.verdict == Verdict.ERROR


def test_cancelled_is_error(ref):
    ev = run(ref, *build(), cancelled=True)
    assert ev.verdict == Verdict.ERROR and ev.execution_state.value == "CANCELLED"


def test_no_observations_never_pass(ref):
    rois, cands, _ = build()
    ev = run(ref, rois, cands, [])
    assert ev.verdict != Verdict.PASS
