"""End-to-end scenarios (mandatory list items 1-46, 68, 70-74) on synthetic evidence."""
import copy
import socket

import numpy as np
import pytest

from comparison_engine import ComparisonConfig, ComparisonEngine, ComparisonOptions, ComparisonStatus
from comparison_engine import synthetic as syn
from tests.comparison.helpers import diagnostic_codes, codes, compare, position, statuses, variant

PASS, FAIL, REVIEW, ERROR = (ComparisonStatus.PASS, ComparisonStatus.FAIL, ComparisonStatus.INCOMPLETE, ComparisonStatus.ERROR)


def edit_obs(obs_id, **fields):
    def fn(perc):
        syn.obs(perc, obs_id).update(fields)
    return fn


def both(fn):
    return dict(insp_edit=fn, insp_original_edit=fn)


# ------------------------------------------------------------------ correct configurations
def test_01_identical_reference_and_inspection_pass():
    r = compare(syn.make_case())
    assert r.status == PASS
    assert r.summary.matched_ferrules == 7 and r.summary.expected_ferrules == 7
    assert r.device.status == "MATCH" and r.device_id.status == "MATCH"
    assert r.alignment.method == "device_relative" and r.alignment.level == 1
    assert not r.defects and not r.review_issues and not r.localization


def test_02_translated_coordinates_pass():
    r = compare(syn.make_case(transform=syn.T(60, 40), out_size=(1000, 700)))
    assert r.status == PASS


@pytest.mark.parametrize("scale,size", [(1.5, (1350, 900)), (0.5, (450, 300))])
def test_03_scaled_image_dimensions_pass(scale, size):
    assert compare(syn.make_case(transform=syn.S(scale), out_size=size)).status == PASS


@pytest.mark.parametrize("dx,dy,size", [(150, 90, (1200, 780)), (-150, -20, (700, 590))])
def test_04_different_crop_margins_pass(dx, dy, size):
    assert compare(syn.make_case(transform=syn.T(dx, dy), out_size=size)).status == PASS


def test_05_legitimately_empty_upper_row_pass():
    s = syn.Spec(upper=[], lower=["-K1", "-K2"])
    r = compare(syn.make_case(ref_spec=s))
    assert r.status == PASS and r.upper == []


def test_06_legitimately_empty_lower_row_pass():
    s = syn.Spec(upper=["-K1", "-K2", "-K3"], lower=[])
    assert compare(syn.make_case(ref_spec=s)).status == PASS


def corrected_unreadable_case():
    original = edit_obs("U02", text=None, status="unreadable", issues=["observation_unreadable"], needs_review=True)
    reviewed = edit_obs("U02", text="-BAR1-L2", status="unreadable", issues=["observation_unreadable"], needs_review=True)
    audit = [{"obs_id": "U02", "field": "text", "original_ai_value": None, "previous_reviewed_value": None,
              "new_reviewed_value": "-BAR1-L2", "associate_name": "Operator", "timestamp": "2026-12-16T00:00:00+00:00",
              "revision": 2, "source": "manual_correction"}]
    return syn.make_case(insp_original_edit=original, insp_edit=reviewed, insp_corrections=audit)


def test_07_41_46_valid_manual_correction_resolves_ocr_and_passes():
    r = compare(corrected_unreadable_case())
    assert r.status == PASS
    p = position(r, "upper", 2)
    assert p.status == "MATCH" and p.human_corrected and p.reliability.ocr == "reliable"
    assert r.corrections["inspection"]["corrected_observations"] == ["U02"]
    assert r.corrections["inspection"]["entries"][0]["actor_authenticated"] is False


# ------------------------------------------------------------------ incorrect configurations
def test_08_device_type_estimate_does_not_override_matching_id_and_wiring():
    r = compare(syn.make_case(insp_spec=variant(lambda s: setattr(s, "device_name", "MCCB"))))
    assert r.status == PASS and not r.defects and not r.incomplete_issues
    assert r.device.status == "MATCH" and r.device_id.status == "MATCH"


def test_09_wrong_device_id_fail():
    r = compare(syn.make_case(insp_spec=variant(lambda s: setattr(s, "device_id", "BAR2"))))
    assert r.status == FAIL and codes(r.defects) == ["WRONG_DEVICE_LABEL"]
    assert r.defects[0].observed_box_px is not None


def test_10_one_wrong_upper_ferrule():
    r = compare(syn.make_case(insp_spec=variant(lambda s: s.upper.__setitem__(1, "-BAR1-L9"))))
    assert r.status == FAIL and codes(r.defects) == ["WRONG_FERRULE_ID"]
    d = r.defects[0]
    assert (d.expected_label, d.observed_label, d.expected_obs_id, d.observed_obs_id) == ("-BAR1-L2", "-BAR1-L9", "U02", "U02")
    assert statuses(r, "upper") == ["MATCH", "WRONG_FERRULE_ID", "MATCH", "MATCH"]


def test_11_one_wrong_lower_ferrule():
    r = compare(syn.make_case(insp_spec=variant(lambda s: s.lower.__setitem__(2, "-BAR1-17"))))
    assert r.status == FAIL and statuses(r, "lower") == ["MATCH", "MATCH", "WRONG_FERRULE_ID"]


def test_12_multiple_wrong_ferrules():
    def fn(s):
        s.upper[0] = "-Q1"; s.upper[3] = "-Q4"; s.lower[1] = "-Q12"
    r = compare(syn.make_case(insp_spec=variant(fn)))
    assert r.status == FAIL and r.summary.wrong_ferrules == 3 and len(r.defects) == 3


@pytest.mark.parametrize("missing,expected", [(1, ["MATCH", "SUSPECTED_MISSING_FERRULE", "MATCH", "MATCH"]),
                                              (0, ["SUSPECTED_MISSING_FERRULE", "MATCH", "MATCH", "MATCH"]),
                                              (3, ["MATCH", "MATCH", "MATCH", "SUSPECTED_MISSING_FERRULE"])])
def test_13_14_15_71_missing_ferrule_without_cascading_mismatch(missing, expected):
    r = compare(syn.make_case(insp_spec=variant(lambda s: s.upper.__setitem__(missing, None))))
    # Synthetic detections alone do not prove physical absence.
    assert r.status == REVIEW
    assert statuses(r, "upper") == expected
    assert diagnostic_codes(r.incomplete_issues) == ["SUSPECTED_MISSING_FERRULE"] and r.summary.wrong_ferrules == 0


def test_16_multiple_missing_ferrules():
    def fn(s):
        s.upper[1] = None; s.upper[2] = None; s.lower[0] = None
    r = compare(syn.make_case(insp_spec=variant(fn)))
    assert r.status == REVIEW and r.summary.incomplete_positions == 3 and r.summary.matched_ferrules == 4


def slotted(upper):
    return syn.Spec(upper=upper, lower=["-K1", "-K2"])


def test_17_extra_middle_ferrule():
    r = compare(syn.make_case(ref_spec=slotted(["A", "B", None, "C", "D"]), insp_spec=slotted(["A", "B", "X", "C", "D"])))
    assert r.status == FAIL and codes(r.defects) == ["EXTRA_FERRULE"]
    assert statuses(r, "upper") == ["MATCH"] * 4
    assert r.unmatched_observations[0].observed_label == "X" and r.unmatched_observations[0].observed_box_px


def test_18_multiple_extra_ferrules():
    r = compare(syn.make_case(ref_spec=slotted(["A", "B", None, "C", "D", None]), insp_spec=slotted(["A", "B", "X", "C", "D", "Y"])))
    assert r.status == FAIL and r.summary.extra_ferrules == 2 and r.summary.matched_ferrules == 6


def test_18b_distinct_extra_between_matched_ferrules_is_confirmed():
    # Both approved ferrules are matched and the additional detection occupies a distinct position.
    r = compare(syn.make_case(ref_spec=slotted([None, "B", None, "C", None]), insp_spec=slotted([None, "B", "Y", "C", None])))
    assert r.status == FAIL and codes(r.defects) == ["EXTRA_FERRULE"]


def test_19_72_adjacent_swap_is_fail_not_label_match():
    r = compare(syn.make_case(insp_spec=variant(lambda s: s.upper.__setitem__(slice(0, 2), [s.upper[1], s.upper[0]]))))
    assert r.status == FAIL
    assert codes(r.defects) == ["SWAPPED_FERRULES"]
    assert statuses(r, "upper")[:2] == ["WRONG_FERRULE_POSITION", "WRONG_FERRULE_POSITION"]
    assert r.summary.swap_groups == 1 and r.summary.wrong_ferrules == 0 and r.summary.misplaced_ferrules == 2
    group = r.defects[0]
    assert position(r, "upper", 1).issue_ids == [group.issue_id] == position(r, "upper", 2).issue_ids
    assert group.diagnostics["relationship"] == "swap"


def test_20_non_adjacent_swap():
    def fn(s):
        s.upper[0], s.upper[3] = s.upper[3], s.upper[0]
    r = compare(syn.make_case(insp_spec=variant(fn)))
    assert codes(r.defects) == ["SWAPPED_FERRULES"] and statuses(r, "upper") == ["WRONG_FERRULE_POSITION", "MATCH", "MATCH", "WRONG_FERRULE_POSITION"]


def test_21_multi_position_permutation():
    def fn(s):
        s.upper[0], s.upper[1], s.upper[2] = s.upper[1], s.upper[2], s.upper[0]
    r = compare(syn.make_case(insp_spec=variant(fn)))
    assert codes(r.defects) == ["SWAPPED_FERRULES"]
    assert r.defects[0].diagnostics["relationship"] == "permutation" and r.defects[0].diagnostics["cycle_length"] == 3


def test_22_cross_row_misplacement():
    def fn(s):
        s.upper[1], s.lower[0] = s.lower[0], s.upper[1]
    r = compare(syn.make_case(insp_spec=variant(fn)))
    assert r.status == FAIL and codes(r.defects) == ["SWAPPED_FERRULES"]
    assert r.defects[0].diagnostics["cross_row"] is True


def test_23_wrong_ferrule_combined_with_missing():
    def fn(s):
        s.upper[0] = "-ZZ"; s.upper[2] = None
    r = compare(syn.make_case(insp_spec=variant(fn)))
    assert statuses(r, "upper") == ["WRONG_FERRULE_ID", "MATCH", "SUSPECTED_MISSING_FERRULE", "MATCH"]
    assert codes(r.defects) == ["WRONG_FERRULE_ID"] and diagnostic_codes(r.incomplete_issues) == ["SUSPECTED_MISSING_FERRULE"]


def test_24_missing_and_extra_in_same_inspection():
    r = compare(syn.make_case(ref_spec=slotted(["A", "B", None, "C"]), insp_spec=slotted(["A", None, "X", "C"])))
    assert codes(r.defects) == ["EXTRA_FERRULE"] and diagnostic_codes(r.incomplete_issues) == ["SUSPECTED_MISSING_FERRULE"]


def test_misplaced_label_into_missing_position_is_wrong_position():
    r = compare(syn.make_case(insp_spec=variant(lambda s: s.upper.__setitem__(slice(1, 3), [None, s.upper[1]]))))
    assert statuses(r, "upper") == ["MATCH", "SUSPECTED_MISSING_FERRULE", "WRONG_FERRULE_POSITION", "MATCH"]


# ------------------------------------------------------------------ ambiguity
def test_25_unreadable_ferrule_is_review_not_wrong():
    r = compare(syn.make_case(**both(edit_obs("U02", text=None, status="unreadable", issues=["observation_unreadable"]))))
    assert r.status == REVIEW and not r.defects
    p = position(r, "upper", 2)
    assert p.status == "UNREADABLE_FERRULE_ID" and p.reliability.presence == "reliable" and p.reliability.ocr == "unavailable"


def test_26_unreadable_device_id_review():
    r = compare(syn.make_case(**both(edit_obs("DEVICE_ID", text=None, status="unreadable"))))
    assert r.status == REVIEW and r.device_id.status == "UNREADABLE_DEVICE_ID"


def test_27_ocr_confusable_characters_are_review_unless_human_confirmed():
    r = compare(syn.make_case(insp_spec=variant(lambda s: s.upper.__setitem__(0, "-BARI-L1"))))
    assert r.status == REVIEW and position(r, "upper", 1).status == "AMBIGUOUS_FERRULE_ID"
    audit = [{"obs_id": "U01", "field": "text", "original_ai_value": "-BAR1-L1", "previous_reviewed_value": "-BAR1-L1",
              "new_reviewed_value": "-BARI-L1", "associate_name": "Op", "timestamp": "t", "revision": 2, "source": "manual_correction"}]
    human = syn.make_case(insp_edit=edit_obs("U01", text="-BARI-L1"), insp_corrections=audit)
    r2 = compare(human)
    assert r2.status == FAIL and position(r2, "upper", 1).status == "WRONG_FERRULE_ID"


def add_upper(perc, obs_id, box, text, **extra):
    o = copy.deepcopy(perc["upper"][0])
    o.update(obs_id=obs_id, box_px=box, text=text, **extra)
    perc["upper"].append(o)


def test_28_duplicate_detection_does_not_create_attention_or_extra():
    def fn(perc):
        b = syn.obs(perc, "U02")["box_px"]
        syn.obs(perc, "U02")["issues"] = ["duplicate_detection"]
        add_upper(perc, "U05", [b[0] + 3, b[1] + 2, b[2] + 3, b[3] + 2], "-BAR1-L2", issues=["duplicate_detection"])
    r = compare(syn.make_case(**both(fn)))
    assert r.status == PASS and not r.defects and not r.review_issues


def test_29_unassigned_ferrule_review():
    def fn(perc):
        o = copy.deepcopy(perc["upper"][0]); o.update(obs_id="X01", row="unassigned", box_px=[700, 300, 740, 360])
        perc["unassigned"].append(o)
    r = compare(syn.make_case(**both(fn)))
    assert r.status == REVIEW and r.unassigned[0].status == "UNASSIGNED_FERRULE"


def test_30_occluded_ferrule_review():
    r = compare(syn.make_case(**both(edit_obs("U03", status="occluded", issues=["observation_occluded"]))))
    assert r.status == REVIEW and position(r, "upper", 3).status == "OCCLUDED_OBSERVATION"


def test_31_32_partially_visible_rows_do_not_confirm_absence():
    for row, idx in (("upper", 3), ("lower", 2)):
        s = variant(lambda sp: getattr(sp, row).__setitem__(idx, None))
        r = compare(syn.make_case(insp_spec=s, **both(lambda p: p["rows"].__setitem__(row, "partial"))))
        assert r.status == REVIEW and not r.defects
        assert position(r, row, idx + 1).status == "COMPARISON_INCONCLUSIVE"


def test_33_row_completely_outside_image_is_review_without_projected_boxes():
    case = syn.make_case(transform=syn.T(0, -140), out_size=(900, 460), **both(lambda p: p["rows"].__setitem__("upper", "not_visible")))
    assert case.insp_meta["perception"]["upper"] == []
    r = compare(case)
    assert r.status == REVIEW and not r.defects
    assert set(statuses(r, "upper")) == {"COMPARISON_INCONCLUSIVE"}
    assert all(p.projected_expected_box_px is None for p in r.upper)


@pytest.mark.parametrize("gap", ["quality", "truncated", "unlocalized"])
def test_34_missing_with_insufficient_absence_evidence_is_suspected(gap):
    def fn(perc):
        if gap == "quality":
            perc["image_quality"]["warnings"] = ["blurry"]
        elif gap == "truncated":
            perc["response_flags"] = ["response_truncated"]
            perc["issues"] = [{"code": "response_truncated", "severity": "review", "message": "truncated", "obs_id": None}]
        else:
            o = copy.deepcopy(perc["upper"][0]); o.update(obs_id="X01", row="unassigned", box_px=None, box_valid=False, box_ai=None)
            perc["unassigned"].append(o)
    r = compare(syn.make_case(insp_spec=variant(lambda s: s.upper.__setitem__(1, None)), **both(fn)))
    assert r.status == REVIEW and not r.defects
    assert position(r, "upper", 2).status == "SUSPECTED_MISSING_FERRULE"


def test_35_ambiguous_geometric_assignment_is_review():
    def fn(perc):
        o = syn.obs(perc, "U02"); b = o["box_px"]; o["box_px"] = [b[0] + 50, b[1], b[2] + 50, b[3]]
    r = compare(syn.make_case(**both(fn)))
    assert r.status == REVIEW and not r.defects
    assert "AMBIGUOUS_CORRESPONDENCE" in diagnostic_codes(r.incomplete_issues)


def test_36_invalid_bounding_box_review():
    r = compare(syn.make_case(**both(edit_obs("U02", box_px=None, box_ai=None, box_valid=False, extraction_flags=["box_missing"]))))
    assert r.status == REVIEW and not r.defects
    assert "INVALID_BOUNDING_BOX" in diagnostic_codes(r.incomplete_issues)
    assert position(r, "upper", 2).status == "SUSPECTED_MISSING_FERRULE"


def test_37_unreliable_alignment_review():
    def fn(perc):
        perc["device"].update(box_px=None, box_ai=None, box_valid=False)
    cfg = ComparisonConfig(registration_enabled=False)
    r = compare(syn.make_case(**both(fn)), config=cfg)
    assert r.status == REVIEW and "COMPARISON_INCONCLUSIVE" in diagnostic_codes(r.incomplete_issues)
    assert r.alignment.reliable is False


def test_37b_misdetected_device_box_falls_back_to_registration():
    def fn(perc):
        b = perc["device"]["box_px"]; perc["device"]["box_px"] = [b[0] - 120, b[1], b[2] + 120, b[3]]
    r = compare(syn.make_case(**both(fn)))
    assert r.alignment.method in ("similarity", "homography") and r.status == PASS


def test_38_multiple_candidate_devices_review():
    def fn(perc):
        perc["devices_reported"] = 2
        perc["issues"] = [{"code": "multiple_devices", "severity": "review", "message": "m", "obs_id": None}]
    r = compare(syn.make_case(**both(fn)))
    assert r.status == REVIEW and "MULTIPLE_CANDIDATE_DEVICES" in diagnostic_codes(r.incomplete_issues)


def test_39_repeated_legitimate_labels():
    s = syn.Spec(upper=["-X1", "-X1", "-X2"], lower=["-K1"])
    assert compare(syn.make_case(ref_spec=s)).status == PASS
    r = compare(syn.make_case(ref_spec=syn.Spec(upper=["A", "A", "B"], lower=["-K1"]),
                              insp_spec=syn.Spec(upper=["A", "B", "A"], lower=["-K1"])))
    assert r.status == FAIL and "SWAPPED_FERRULES" not in codes(r.defects)
    assert statuses(r, "upper") == ["MATCH", "WRONG_FERRULE_POSITION", "WRONG_FERRULE_ID"]


def test_40_incomplete_golden_reference_review():
    r = compare(syn.make_case(ref_edit=lambda p: p["rows"].__setitem__("lower", "partial"),
                              ref_original_edit=lambda p: p["rows"].__setitem__("lower", "partial")))
    assert r.status == REVIEW and "REFERENCE_INCOMPLETE" in diagnostic_codes(r.incomplete_issues)
    assert r.reference_quality["usable_for_pass"] is False


def test_40b_reference_unassigned_blocks_pass():
    def fn(perc):
        o = copy.deepcopy(perc["upper"][0]); o.update(obs_id="X01", row="unassigned", box_px=[700, 300, 740, 360]); perc["unassigned"].append(o)
    r = compare(syn.make_case(ref_edit=fn, ref_original_edit=fn))
    assert r.status == REVIEW and "REFERENCE_INCOMPLETE" in diagnostic_codes(r.incomplete_issues)


# ------------------------------------------------------------------ correction provenance
def test_42_unaudited_label_change_is_review():
    r = compare(syn.make_case(insp_edit=edit_obs("U02", text="-BAR1-L2X")))
    assert r.status == REVIEW and position(r, "upper", 2).status == "UNRESOLVED_MANUAL_CORRECTION"


def test_42b_audit_chain_that_does_not_match_values_is_review():
    audit = [{"obs_id": "U02", "field": "text", "original_ai_value": "-BAR1-L2", "previous_reviewed_value": "-BAR1-L2",
              "new_reviewed_value": "SOMETHING-ELSE", "associate_name": "Op", "timestamp": "t", "revision": 2}]
    r = compare(syn.make_case(insp_edit=edit_obs("U02", text="-BAR1-L7"), insp_corrections=audit))
    assert r.status == REVIEW and position(r, "upper", 2).status == "UNRESOLVED_MANUAL_CORRECTION"


def test_43_label_correction_does_not_resolve_occlusion():
    original = edit_obs("U02", text=None, status="occluded", issues=["observation_occluded"])
    reviewed = edit_obs("U02", text="-BAR1-L2", status="occluded", issues=["observation_occluded"])
    audit = [{"obs_id": "U02", "field": "text", "original_ai_value": None, "previous_reviewed_value": None,
              "new_reviewed_value": "-BAR1-L2", "associate_name": "Op", "timestamp": "t", "revision": 2}]
    r = compare(syn.make_case(insp_original_edit=original, insp_edit=reviewed, insp_corrections=audit))
    assert r.status == REVIEW and position(r, "upper", 2).status == "OCCLUDED_OBSERVATION"


def test_44_manually_edited_coordinates_are_rejected():
    r = compare(syn.make_case(insp_edit=edit_obs("U02", box_px=[400, 30, 450, 120])))
    assert r.status == ERROR and codes(r.errors) == ["STRUCTURAL_EVIDENCE_MODIFIED"]


def test_45_original_and_reviewed_disagree_on_image():
    r = compare(syn.make_case(insp_original_edit=lambda p: p.__setitem__("inspection_id", "z" * 32)))
    assert r.status == ERROR and codes(r.errors) == ["INVALID_INSPECTION_METADATA"]


def test_reference_status_correction_in_phase2_format_is_accepted():
    original = edit_obs("U01", text=None, status="unreadable", issues=["observation_unreadable"])
    reviewed = edit_obs("U01", text="-BAR1-L1", status="ok", issues=["observation_unreadable"])
    audit = [{"obs_id": "U01", "field": "text", "before": None, "after": "-BAR1-L1", "admin_name": "Admin", "timestamp": "t", "revision": 2},
             {"obs_id": "U01", "field": "status", "before": "unreadable", "after": "ok", "admin_name": "Admin", "timestamp": "t", "revision": 2}]
    r = compare(syn.make_case(ref_original_edit=original, ref_edit=reviewed, ref_corrections=audit))
    assert r.status == PASS


# ------------------------------------------------------------------ integrity
def test_dict_inputs_without_digest_require_explicit_opt_out():
    case = syn.make_case()
    r = ComparisonEngine().compare(case.ref_meta, case.insp_meta, case.reference_image, case.inspection_image)
    assert r.status == ERROR and codes(r.errors) == ["MISSING_EVIDENCE"]
    r = ComparisonEngine().compare(case.ref_meta, case.insp_meta, case.reference_image, case.inspection_image,
                                   ComparisonOptions(verify_reference_digest=False))
    assert r.status == ERROR and codes(r.errors) == ["INTEGRITY_FAILURE"]
    r = ComparisonEngine().compare(case.ref_meta, case.insp_meta, case.reference_image, case.inspection_image,
                                   reference_metadata_sha256=syn.sha(case.golden_reference))
    assert r.status == ERROR


def test_array_images_cannot_produce_pass_without_hash_verification():
    case = syn.make_case()
    r = ComparisonEngine().compare(case.golden_reference, case.inspection, syn.render(syn.default_spec()), case.insp_rgb)
    assert r.status == ERROR and codes(r.errors) == ["INTEGRITY_FAILURE"]


# ------------------------------------------------------------------ determinism and safety
def test_68_repeated_runs_are_substantively_identical():
    case = syn.make_case(insp_spec=variant(lambda s: s.upper.__setitem__(1, None)), transform=syn.R(3) @ syn.S(0.9), out_size=(900, 600))
    first = compare(case, alignment="registration").substantive_dict()
    for _ in range(4):
        assert compare(case, alignment="registration").substantive_dict() == first
    assert compare(case).fingerprint == compare(case).fingerprint


def test_70_input_ordering_does_not_change_spatial_correspondence():
    def shuffle(perc):
        perc["upper"] = list(reversed(perc["upper"]))
        perc["lower"] = [perc["lower"][2], perc["lower"][0], perc["lower"][1]]
    base = compare(syn.make_case(insp_spec=variant(lambda s: s.upper.__setitem__(2, "-W"))))
    shuffled = compare(syn.make_case(insp_spec=variant(lambda s: s.upper.__setitem__(2, "-W")), **both(shuffle)))
    pick = lambda r: [(p.row, p.position_index, p.observed_obs_id, p.status) for p in [*r.upper, *r.lower]]
    assert pick(base) == pick(shuffled)


def test_73_no_network_access_during_comparison(monkeypatch):
    def blocked(*a, **k):
        raise AssertionError("network access attempted")
    monkeypatch.setattr(socket, "socket", blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)
    case = syn.make_case(transform=syn.R(4), out_size=(900, 600))
    assert compare(case, alignment="registration").status in (PASS, REVIEW)
    assert compare(case).status in (PASS, REVIEW)


def test_74_inputs_are_not_mutated():
    case = syn.make_case()
    ref, insp = copy.deepcopy(case.ref_meta), copy.deepcopy(case.insp_meta)
    arr = case.insp_rgb.copy()
    ComparisonEngine().compare(case.ref_meta, case.insp_meta, case.reference_image, case.insp_rgb,
                               reference_metadata_sha256=syn.sha(case.golden_reference))
    assert case.ref_meta == ref and case.insp_meta == insp and np.array_equal(arr, case.insp_rgb)


def test_summary_and_status_cannot_contradict_records():
    r = compare(syn.make_case(insp_spec=variant(lambda s: s.upper.__setitem__(1, None))))
    data = r.to_dict()
    data["summary"]["suspected_missing_ferrules"] = 0
    with pytest.raises(ValueError):
        type(r).model_validate(data)
    data = r.to_dict(); data["status"] = "PASS"
    with pytest.raises(ValueError):
        type(r).model_validate(data)


def test_internal_failure_becomes_error_never_pass(monkeypatch):
    from comparison_engine import engine as engine_module
    monkeypatch.setattr(engine_module._Run, "_match_rows", lambda self: 1 / 0)
    r = compare(syn.make_case())
    assert r.status == ERROR and codes(r.errors) == ["COMPARISON_INTERNAL_ERROR"]
