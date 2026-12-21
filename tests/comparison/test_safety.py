"""Additional checks for conservative decisions at the perception boundary."""
import copy

from comparison_engine import ComparisonEngine
from comparison_engine import synthetic as syn
import pytest


def compare_case(case):
    return ComparisonEngine().compare(*case.args())


def test_changed_review_flags_are_structural_evidence_tampering():
    def alter(perception):
        perception["upper"][0]["needs_review"] = True
        perception["upper"][0]["issues"] = ["row_assignment_suspect"]
    result = compare_case(syn.make_case(insp_edit=alter))
    assert result.status.value == "ERROR"
    assert result.errors[0].code == "STRUCTURAL_EVIDENCE_MODIFIED"


def test_multiple_target_devices_cannot_confirm_a_wrong_label():
    def alter(perception):
        perception["devices_reported"] = 2
        perception["upper"][0]["text"] = "-WRONG"
    result = compare_case(syn.make_case(insp_edit=alter, insp_original_edit=alter))
    assert result.status.value == "INCOMPLETE"
    assert not result.defects


def test_missing_device_id_location_cannot_pass():
    def alter(perception):
        perception["device_id"].update(box_px=None, box_ai=None, box_valid=False)
    result = compare_case(syn.make_case(insp_edit=alter, insp_original_edit=alter))
    assert result.status.value == "INCOMPLETE"
    assert result.device_id.status == "AMBIGUOUS_DEVICE_ID"


def test_identical_overlapping_detections_are_deduplicated_without_provider_flags():
    def alter(perception):
        duplicate = copy.deepcopy(perception["upper"][0])
        duplicate["obs_id"] = "U99"
        perception["upper"].append(duplicate)
    result = compare_case(syn.make_case(insp_edit=alter, insp_original_edit=alter))
    assert result.status.value == "PASS"
    assert not result.defects and not result.review_issues


def test_conflicting_overlapping_detections_cannot_pass():
    def alter(perception):
        duplicate = copy.deepcopy(perception["upper"][0])
        duplicate.update(obs_id="U99", text="CONFLICTING-ID")
        perception["upper"].append(duplicate)
    result = compare_case(syn.make_case(insp_edit=alter, insp_original_edit=alter))
    assert result.status.value != "PASS" and not result.defects


def test_processing_flag_alone_does_not_override_complete_evidence():
    def alter(perception):
        perception["status"] = "NEEDS_REVIEW"
    result = compare_case(syn.make_case(insp_edit=alter, insp_original_edit=alter))
    assert result.status.value == "PASS"
    assert not result.defects


def test_observation_review_flag_alone_does_not_override_complete_evidence():
    def alter(perception):
        perception["upper"][0]["needs_review"] = True
        perception["upper"][0]["issues"] = []
    result = compare_case(syn.make_case(insp_edit=alter, insp_original_edit=alter))
    assert result.status.value == "PASS"
    assert not result.defects and not result.incomplete_issues


@pytest.mark.parametrize("obs_id", ["U01", "unknown-observation"])
def test_scoped_localization_diagnostic_does_not_override_positive_geometry(obs_id):
    def alter(perception):
        perception["issues"].append({"code": "unresolved_localization", "severity": "review",
                                     "message": "Location requires review.", "obs_id": obs_id})
    result = compare_case(syn.make_case(insp_edit=alter, insp_original_edit=alter))
    assert result.status.value == "PASS" and not result.review_issues


def test_reference_localization_diagnostic_does_not_override_positive_geometry():
    def alter(perception):
        perception["issues"].append({"code": "unresolved_localization", "severity": "review",
                                     "message": "Location requires review.", "obs_id": "U01"})
    result = compare_case(syn.make_case(ref_edit=alter, ref_original_edit=alter))
    assert result.status.value == "PASS" and not result.review_issues


def test_legacy_model_diagnostic_flags_do_not_override_positive_evidence():
    def alter(perception):
        perception["status"] = "NEEDS_REVIEW"
        perception["model_issues"] = ["partial_visibility", "duplicate_detection"]
    result = compare_case(syn.make_case(insp_edit=alter, insp_original_edit=alter))
    assert result.status.value == "PASS" and not result.review_issues


def test_audited_device_name_correction_resolves_name_only_warning():
    def original(perception):
        perception["device"].update(name=None, issues=["device_name_unreadable"], needs_review=True)

    def reviewed(perception):
        original(perception)
        perception["device"]["name"] = "VMR"

    corrections = [{"obs_id": "DEVICE", "field": "name", "original_ai_value": None,
                    "previous_reviewed_value": None, "new_reviewed_value": "VMR",
                    "associate_name": "Operator", "source": "manual_correction"}]
    result = compare_case(syn.make_case(insp_original_edit=original, insp_edit=reviewed,
                                        insp_corrections=corrections))
    assert result.status.value == "PASS"
    assert result.device.human_corrected


def test_reference_status_correction_can_resolve_text_without_changing_geometry():
    def original(perception):
        syn.obs(perception, "U01").update(status="ambiguous", issues=["observation_ambiguous"], needs_review=True)

    def reviewed(perception):
        original(perception)
        syn.obs(perception, "U01")["status"] = "ok"

    corrections = [{"obs_id": "U01", "field": "status", "before": "ambiguous", "after": "ok",
                    "admin_name": "Administrator"}]
    result = compare_case(syn.make_case(ref_original_edit=original, ref_edit=reviewed,
                                        ref_corrections=corrections))
    assert result.status.value == "PASS"


def test_reference_processing_flag_alone_does_not_override_complete_evidence():
    def alter(perception):
        perception["status"] = "NEEDS_REVIEW"
    result = compare_case(syn.make_case(ref_edit=alter, ref_original_edit=alter))
    assert result.status.value == "PASS"


def test_audited_name_correction_and_processing_flag_leave_valid_evidence_matched():
    def original(perception):
        perception["status"] = "NEEDS_REVIEW"
        perception["device"]["name"] = "Old name"

    def reviewed(perception):
        perception["status"] = "NEEDS_REVIEW"
        perception["device"]["name"] = "VMR"

    corrections = [{"obs_id": "DEVICE", "field": "name", "original_ai_value": "Old name",
                    "previous_reviewed_value": "Old name", "new_reviewed_value": "VMR",
                    "associate_name": "Operator"}]
    result = compare_case(syn.make_case(insp_original_edit=original, insp_edit=reviewed,
                                        insp_corrections=corrections))
    assert result.status.value == "PASS"
