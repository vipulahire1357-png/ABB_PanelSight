"""Scenario tests 1-17 of the Phase 4 specification (synthetic, offline)."""
from dataclasses import replace
import pytest

from hierarchical_comparison import Verdict
from hierarchical_comparison.synthetic import DeviceSpec, FerruleSpec, build_case, terminal_group, transform_devices

from .helpers import diagnostic_codes as codes, device, fuses, mcb, run, slot, two_groups, verification


# 1
def test_correct_single_mcb_passes():
    r = run(build_case([mcb()], [mcb()], tag="mcb"))
    assert r.status == Verdict.PASS, r.status_reason
    assert r.summary.slots == 6 and r.summary.slots_pass == 6 and r.devices[0].label.status == "CORRECT"


# 2
def test_multi_device_terminal_blocks_pass_and_are_hierarchical():
    ref = [terminal_group(100, 200, "X1", ["-X1-1", "-X1-2"], ["-X1-3", "-X1-4"]),
           terminal_group(200, 300, "X2", ["-X2-1", "-X2-2"], ["-X2-3", "-X2-4"]),
           terminal_group(300, 600, "X9", [f"-X9-{i}" for i in range(1, 7)], [f"-X9-{i}" for i in range(7, 13)])]
    r = run(build_case(ref, ref, tag="tb3"))
    assert r.status == Verdict.PASS, r.status_reason
    assert [d.reference_device_key for d in r.devices] == ["REF-D01", "REF-D02", "REF-D03"]
    assert r.summary.slots == 20 and all(d.verdict == Verdict.PASS for d in r.devices)


# 3
def test_five_independent_fuse_holders_and_single_device_failure():
    ok = run(build_case(fuses(), fuses(), tag="f5"))
    assert ok.status == Verdict.PASS and ok.summary.matched_devices == 5
    bad = fuses(upper=["-F201-1", "-F202-1", "-F999-1", "-F204-1", "-F205-1"])
    r = run(build_case(fuses(), bad, tag="f5b"))
    assert r.status == Verdict.FAIL and codes(r, "defect") == ["WRONG_FERRULE_ID"]
    assert [d.verdict for d in r.devices].count(Verdict.FAIL) == 1 and device(r, "REF-D03").verdict == Verdict.FAIL


# 4
def test_missing_and_wrong_device_labels():
    ref = two_groups()
    missing = [replace(ref[0], label=None, label_state="absent"), ref[1]]
    r = run(build_case(ref, missing, tag="lblmiss"))
    assert r.status == Verdict.FAIL and codes(r, "defect") == ["MISSING_DEVICE_LABEL"]
    assert device(r, "REF-D01").label.status == "MISSING"
    wrong = [replace(ref[0], label="X7"), ref[1]]
    r = run(build_case(ref, wrong, tag="lblwrong"))
    assert codes(r, "defect") == ["WRONG_DEVICE_LABEL"] and device(r, "REF-D01").label.observed_text == "X7"


def test_device_without_label_remains_compared():
    ref = [replace(d, label=None, label_state="absent") for d in two_groups()]
    r = run(build_case(ref, ref, tag="nolabel"))
    assert r.status == Verdict.PASS, r.status_reason
    assert all(d.label.status == "CORRECT_NO_LABEL" for d in r.devices) and r.summary.slots == 4


# 5
def test_swapped_device_labels_reported_once():
    ref = two_groups()
    swapped = [replace(ref[0], label="X2"), replace(ref[1], label="X1")]
    r = run(build_case(ref, swapped, tag="lblswap"))
    assert codes(r, "defect") == ["SWAPPED_DEVICE_LABELS"]
    assert {d.label.status for d in r.devices} == {"SWAPPED"}
    assert all(c.label_corroboration == "disagrees" for c in r.correspondences)  # geometry, not OCR, matched devices


# 6 and 7 - the practical example
def _example():
    ref = two_groups()
    insp = [terminal_group(100, 200, "X1", ["-X1-2", "-X1-1"]), terminal_group(200, 300, "X2", ["-X2-1", "-X2-2"], skip_up=(1,))]
    return build_case(ref, insp, tag="example")


def test_suspected_missing_ferrule_without_absence_evidence():
    r = run(_example())
    assert r.status == Verdict.FAIL
    assert codes(r, "defect") == ["SWAPPED_FERRULES"] and codes(r, "incomplete") == ["SUSPECTED_MISSING_FERRULE"]
    s = slot(r, "REF-D02-U02")
    assert s.status == "SUSPECTED_MISSING_FERRULE" and s.observed == [] and s.projected_expected_box_px
    f = next(f for f in r.findings if f.supporting_evidence.get("diagnostic_code") == "SUSPECTED_MISSING_FERRULE")
    assert f.reason_code == "no_positive_absence_evidence" and f.observed_box_px is None
    assert device(r, "REF-D01").verdict == Verdict.FAIL and device(r, "REF-D02").verdict == Verdict.INCOMPLETE


def test_missing_ferrule_confirmed_with_attestation():
    case = _example()
    base = run(case)
    att = case.attest("ferrule_slot", "REF-D02-U02", slot(base, "REF-D02-U02").projected_expected_box_px)
    r = run(case, absence_attestations=[att])
    assert codes(r, "defect") == ["MISSING_FERRULE", "SWAPPED_FERRULES"] and codes(r, "incomplete") == []
    assert device(r, "REF-D02").verdict == Verdict.FAIL
    assert r.evidence.attestation_sha256 == [att.attestation_sha256]


def test_attestation_not_covering_projection_stays_suspected():
    case = _example()
    att = case.attest("ferrule_slot", "REF-D02-U02", (0, 900, 50, 950))
    r = run(case, absence_attestations=[att])
    f = next(f for f in r.findings if f.supporting_evidence.get("diagnostic_code") == "SUSPECTED_MISSING_FERRULE")
    assert f.reason_code == "attestation_does_not_cover_expected_region"


def test_only_missing_without_evidence_is_review_not_fail():
    ref = two_groups()
    insp = [ref[0], terminal_group(200, 300, "X2", ["-X2-1", "-X2-2"], skip_up=(1,))]
    r = run(build_case(ref, insp, tag="onlymiss"))
    assert r.status == Verdict.INCOMPLETE and codes(r) == ["SUSPECTED_MISSING_FERRULE"]


# 8
def test_extra_ferrule_at_verified_empty_terminal():
    ref = [terminal_group(100, 250, "X1", ["-X1-1", "-X1-2", None])]
    insp = [terminal_group(100, 250, "X1", ["-X1-1", "-X1-2", "-X1-3"])]
    r = run(build_case(ref, insp, tag="extraf"))
    assert codes(r, "defect") == ["EXTRA_FERRULE"] and slot(r, "REF-D01-U03").status == "EXTRA_FERRULE"


def test_extra_device_requires_verified_reference():
    ref, insp = fuses(texts=("F201", "F202")), fuses(texts=("F201", "F202", "F203"))
    r = run(build_case(ref, insp, tag="extradev"))
    assert codes(r, "defect") == ["EXTRA_DEVICE"]
    extra = next(d for d in r.devices if d.reference_device_obs_id is None)
    assert extra.verdict == Verdict.FAIL and extra.correspondence_status == "unmatched_inspection"
    assert {u.reason for u in r.unmatched_observations} == {"parent_device_unmatched"}


def test_missing_device_suspected_then_attested():
    ref, insp = fuses(texts=("F201", "F202", "F203")), fuses(texts=("F201", "F202"))
    case = build_case(ref, insp, tag="missdev")
    r = run(case)
    assert codes(r) == ["COMPARISON_INCONCLUSIVE"] and r.status == Verdict.INCOMPLETE
    assert r.findings[0].reason_code == "required_device_not_observed"
    d = device(r, "REF-D03")
    att = case.attest("device", "REF-D03", d.projected_expected_box_px)
    r2 = run(case, absence_attestations=[att])
    assert codes(r2) == ["MISSING_DEVICE"] and r2.status == Verdict.FAIL
    assert all(s.status == "NOT_COMPARED" for s in device(r2, "REF-D03").upper.slots)


# 9
def test_wrong_ferrule_id():
    ref = two_groups()
    insp = two_groups(up2=("-X2-1", "-X2-9"))
    r = run(build_case(ref, insp, tag="wrongid"))
    f = next(f for f in r.findings if f.code == "WRONG_FERRULE_ID")
    assert f.expected_value == "-X2-2" and f.observed_value == "-X2-9" and f.slot_ids == ["REF-D02-U02"]
    assert f.observed_box_px and f.projected_expected_box_px and codes(r) == ["WRONG_FERRULE_ID"]


# 10
def test_swapped_lower_ferrules():
    ref = two_groups(lo1=("-X1-3", "-X1-4"), lo2=("-X2-3", "-X2-4"))
    insp = two_groups(lo1=("-X1-4", "-X1-3"), lo2=("-X2-3", "-X2-4"))
    r = run(build_case(ref, insp, tag="swaplo"))
    assert codes(r) == ["SWAPPED_FERRULES"]
    f = r.findings[0]
    assert f.row == "lower" and f.slot_ids == ["REF-D01-L01", "REF-D01-L02"]


# 11
def test_ferrule_connected_to_wrong_device_reported_once():
    ref = two_groups()
    insp = [terminal_group(100, 200, "X1", ["-X1-1", "-X2-2"]), terminal_group(200, 300, "X2", ["-X2-1", None])]
    r = run(build_case(ref, insp, tag="wrongdev"))
    assert codes(r) == ["FERRULE_WRONG_DEVICE"]
    f = r.findings[0]
    assert f.expected_value == "-X1-2" and f.observed_value == "-X2-2"
    assert slot(r, "REF-D02-U02").status == "RELOCATED_ELSEWHERE" and device(r, "REF-D02").verdict == Verdict.FAIL


def test_ferrule_connected_to_wrong_row():
    ref = two_groups(lo1=("-X1-3", "-X1-4"), lo2=("-X2-3", "-X2-4"))
    insp = [terminal_group(100, 200, "X1", ["-X1-1", None], ["-X1-3", "-X1-2"]), ref[1]]
    r = run(build_case(ref, insp, tag="wrongrow"))
    assert codes(r) == ["FERRULE_WRONG_ROW"] and r.findings[0].observed_value == "-X1-2"


# 12
def test_duplicate_ocr_ids_are_not_matched_across_terminals():
    ref = two_groups()
    insp = two_groups(up1=("-X1-1", "-X1-1"))
    r = run(build_case(ref, insp, tag="dupid"))
    f = next(f for f in r.findings if f.code == "WRONG_FERRULE_ID")
    assert f.slot_ids == ["REF-D01-U02"] and f.supporting_evidence["duplicate_observed_id"] is True
    assert slot(r, "REF-D01-U01").status == "MATCH"


def test_identical_ids_on_other_device_do_not_cross_match():
    ref = two_groups(up1=("-A-1", "-A-2"), up2=("-A-1", "-A-2"))
    insp = two_groups(up1=("-A-1", "-A-2"), up2=("-A-1", None))
    r = run(build_case(ref, insp, tag="crossdup"))
    assert codes(r) == ["SUSPECTED_MISSING_FERRULE"] and r.findings[0].slot_ids == ["REF-D02-U02"]


# 13
def _stacked(texts):
    up = tuple(FerruleSpec(t, (110, y0, 190, y0 + 28)) for t, y0 in zip(texts, (232, 262)) if t)
    return DeviceSpec("terminal_block", (100, 300, 200, 600), "X1", upper=up, upper_positions=1, lower_positions=0, capacity=2)


def test_multiple_ferrules_at_verified_multi_capacity_terminal():
    r = run(build_case([_stacked(["-X1-1", "-X1-1A"])], [_stacked(["-X1-1A", "-X1-1"])], tag="cap2"))
    assert r.status == Verdict.PASS, r.status_reason
    s = slot(r, "REF-D01-U01")
    assert s.capacity == 2 and len(s.observed) == 2 and s.status == "MATCH"
    r2 = run(build_case([_stacked(["-X1-1", "-X1-1A"])], [_stacked(["-X1-1", None])], tag="cap2m"))
    assert codes(r2) == ["SUSPECTED_MISSING_FERRULE"] and r2.findings[0].expected_value == "-X1-1A"


# 14
def test_unreadable_ocr_is_review_and_human_correction_resolves_it():
    ref = two_groups()
    bad = [terminal_group(100, 200, "X1", ["-X1-1", "-X1-2"]), ref[1]]
    f = bad[0].upper[1]
    bad[0] = replace(bad[0], upper=(bad[0].upper[0], replace(f, text=None, status="unreadable")))
    r = run(build_case(ref, bad, tag="unread"))
    assert r.status == Verdict.INCOMPLETE and codes(r) == ["UNREADABLE_FERRULE_ID"]
    fixed = [replace(bad[0], upper=(bad[0].upper[0], replace(f, text=None, status="unreadable", corrected_text="-X1-2"))), ref[1]]
    r2 = run(build_case(ref, fixed, tag="unreadfix"))
    assert r2.status == Verdict.PASS, r2.status_reason
    o = slot(r2, "REF-D01-U02").observed[0]
    assert o.text_source == "human_correction" and o.human_corrected and r2.evidence.inspection_corrections == 2


def test_adaptive_verification_resolves_and_conflicts():
    ref = two_groups()
    bad = [terminal_group(100, 200, "X1", ["-X1-1", "-X1-2"]), ref[1]]
    bad[0] = replace(bad[0], upper=(bad[0].upper[0], replace(bad[0].upper[1], text=None, status="unreadable")))
    case = build_case(ref, bad, tag="phase3")
    r = run(case, inspection_verification=verification(case, "D01-U02", text="-X1-2"))
    assert r.status == Verdict.PASS and slot(r, "REF-D01-U02").observed[0].text_source == "adaptive_verification"
    r2 = run(case, inspection_verification=verification(case, "D01-U02", text="-X1-2", outcome="conflict",
                                                         review_required=True))
    assert r2.status == Verdict.INCOMPLETE and codes(r2) == ["COMPARISON_INCONCLUSIVE"]
    assert r2.findings[0].reason_code == "terminal_not_fully_matched"


@pytest.mark.parametrize("obs_id,task,text,code", [
    ("D01-ID", "device_label", "X0", "WRONG_DEVICE_LABEL"),
    ("D01-U01", "ferrule_ocr", "-X0-1", "WRONG_FERRULE_ID"),
])
def test_confusable_identifier_requires_independent_reading(obs_id, task, text, code):
    ref = two_groups(up1=("-XO-1", "-XO-2"), labels=("XO", "X2"))
    obs = two_groups(up1=("-X0-1", "-XO-2"), labels=("X0", "X2"))
    case = build_case(ref, obs, tag="confusable-" + task)
    assert run(case).status == Verdict.INCOMPLETE
    conflict = verification(case, obs_id, text=text, task=task, outcome="conflict", review_required=True)
    assert run(case, inspection_verification=conflict).status == Verdict.INCOMPLETE
    evidence = verification(case, obs_id, text=text, task=task)
    result = run(case, inspection_verification=evidence)
    assert result.status == Verdict.FAIL and code in codes(result)


@pytest.mark.parametrize("obs_id,task", [("D01-U02", "ferrule_ocr"), ("D01-ID", "device_label")])
def test_positive_primary_match_survives_conflicting_optional_verification(obs_id, task):
    case = build_case(two_groups(), two_groups(), tag="positive-conflict-" + task)
    evidence = verification(case, obs_id, text="OTHER", outcome="conflict", review_required=True, task=task)
    result = run(case, inspection_verification=evidence)
    assert result.status == Verdict.PASS, result.status_reason
    assert not result.findings


# 15
def test_partial_visibility_and_occlusion_never_confirm_absence():
    ref = two_groups()
    partial = [ref[0], replace(ref[1], partial=True, fraction=0.5)]
    r = run(build_case(ref, partial, tag="partial"))
    assert r.status == Verdict.PASS and not codes(r, "defect")
    occluded = [replace(ref[0], label=None, label_state="not_visible"), ref[1]]
    r2 = run(build_case(ref, occluded, tag="occl"))
    assert r2.status == Verdict.INCOMPLETE and codes(r2) == ["OCCLUSION"]
    rows = [ref[0], replace(terminal_group(200, 300, "X2", ["-X2-1", "-X2-2"], skip_up=(1,)), rows=("partial", "empty"))]
    case = build_case(ref, rows, tag="rowpart")
    base = run(case)
    assert "MISSING_FERRULE" not in codes(base)


# 16
def test_translated_scaled_rotated_crop_passes_with_supplied_orientation():
    ref = two_groups(lo1=("-X1-3", "-X1-4"), lo2=("-X2-3", "-X2-4"))
    insp = transform_devices(ref, scale=1.25, dx=60, dy=-40, angle_deg=3.0, centre=(500, 500))
    r = run(build_case(ref, insp, insp_size=(1300, 1200), inspection_orientations={"D01": 3.0, "D02": 3.0}, tag="rot"))
    assert r.status == Verdict.PASS, r.status_reason
    assert abs(r.alignment.rotation_deg - 3.0) < 0.3 and abs(r.alignment.scale - 1.25) < 0.02


def test_rotation_without_device_orientation_is_not_pass():
    ref = two_groups()
    insp = transform_devices(ref, angle_deg=6.0, centre=(500, 500))
    r = run(build_case(ref, insp, tag="rotnoori"))
    assert r.status != Verdict.PASS


def test_translation_and_crop_size_change():
    ref = fuses()
    insp = transform_devices(ref, dx=-80, dy=50)
    r = run(build_case(ref, insp, insp_size=(700, 900), tag="trans"))
    assert r.status == Verdict.PASS, r.status_reason


# 17
def test_ambiguous_device_correspondence_is_review():
    ref = fuses(texts=("F201",))
    insp = fuses(texts=("F201", "F201"))
    r = run(build_case(ref, insp, tag="ambig"))
    assert r.status == Verdict.INCOMPLETE and not codes(r, "defect")
    assert "COMPARISON_INCONCLUSIVE" in codes(r)


def test_wrong_device_type_at_corresponding_position():
    ref = [mcb()]
    insp = [replace(mcb(), device_type="fuse")]
    r = run(build_case(ref, insp, tag="wrongtype"))
    assert codes(r, "defect") == ["WRONG_DEVICE_TYPE"] and r.status == Verdict.FAIL


def test_provisional_slots_match_only_when_positive_evidence_agrees():
    ref = two_groups()
    case = build_case(ref, ref, admin=False, tag="prov")
    r = run(case)
    assert r.status == Verdict.PASS and not codes(r)
    assert {s.status for d in r.devices for s in d.upper.slots} == {"MATCH"}
    insp = two_groups(up2=("-X2-1", "-X2-9"))
    r2 = run(build_case(ref, insp, admin=False, tag="prov2"))
    assert not codes(r2, "defect") and "COMPARISON_INCONCLUSIVE" in codes(r2)
