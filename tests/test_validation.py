import pytest

from inspection_engine.config import Settings
from inspection_engine.exceptions import ResponseParseError
from inspection_engine.schemas import PerceptionResult, ProcessingStatus, ProviderInfo
from inspection_engine.sorting import sort_and_number
from inspection_engine.validation import apply_extraction, assess, build_extraction, parse_model_json

from .conftest import SYN_H, SYN_LOWER, SYN_UPPER, SYN_W, synthetic_response

S = Settings()


def run(data, w=SYN_W, h=SYN_H):
    r = PerceptionResult(inspection_id="i", timestamp="t", status=ProcessingStatus.ERROR,
                         provider=ProviderInfo(model="m", endpoint_path="/p", prompt_version="v"))
    apply_extraction(r, build_extraction(data, w, h, S))
    sort_and_number(r)
    assess(r, S)
    return r


def codes(r, obs_id=None):
    return {i.code for i in r.issues if obs_id is None or i.obs_id == obs_id}


def test_clean_response_complete_with_exact_boxes():
    r = run(synthetic_response())
    assert r.status == ProcessingStatus.COMPLETE, r.issues
    assert [o.text for o in r.upper] == list(SYN_UPPER)  # sorted left-to-right
    assert [o.box_px for o in r.upper] == list(SYN_UPPER.values())
    assert [o.box_px for o in r.lower] == list(SYN_LOWER.values())
    assert r.device.box_px == [252, 150, 648, 450] and r.device_id.text == "BAR1"


def test_parse_json_variants():
    assert parse_model_json('```json\n{"a": 1}\n```')[0] == {"a": 1}
    data, flags = parse_model_json('Here: {"a": 2} done')
    assert data == {"a": 2} and flags == ["json_extracted_from_text"]
    for bad in ["", "not json", "[1,2]", '{"a": ']:
        with pytest.raises(ResponseParseError):
            parse_model_json(bad)


def test_unexpected_structure_rejected():
    with pytest.raises(ResponseParseError):
        build_extraction({"detections": []}, 100, 100, S)


def test_missing_device_needs_review_not_fabricated():
    r = run(synthetic_response(device=None))
    assert r.device is None and r.device_id is None
    assert "device_not_detected" in codes(r) and r.status == ProcessingStatus.NEEDS_REVIEW


def test_multiple_devices():
    r = run(synthetic_response(devices=2))
    assert "multiple_devices" in codes(r) and r.status == ProcessingStatus.NEEDS_REVIEW


def test_no_ferrules_confirmed_empty_is_complete():
    r = run(synthetic_response(upper=[], lower=[], rows={"upper": "empty", "lower": "empty"}))
    assert r.status == ProcessingStatus.COMPLETE and not r.upper and not r.lower


def test_empty_row_unconfirmed_or_not_visible():
    r = run(synthetic_response(lower=[], rows={"upper": "present"}))
    assert "row_empty_unconfirmed" in codes(r)
    r2 = run(synthetic_response(lower=[], rows={"upper": "present", "lower": "not_visible"}))
    assert "row_not_visible" in codes(r2)
    r3 = run(synthetic_response(rows={"upper": "present", "lower": "empty"}))
    assert "row_state_conflict" in codes(r3)


def test_unreadable_ferrule_kept_with_null_text():
    data = synthetic_response()
    data["lower"][1] = {"id": None, "box": data["lower"][1]["box"], "status": "unreadable"}
    r = run(data)
    l2 = r.lower[1]
    assert l2.text is None and l2.status == "unreadable" and l2.needs_review and l2.box_px is not None
    assert "observation_unreadable" in codes(r, "L02")


def test_status_ok_with_null_id_corrected():
    data = synthetic_response()
    data["upper"][0]["id"] = None
    r = run(data)
    o = [x for x in r.upper if x.text is None][0]
    assert o.status == "unreadable" and "status_corrected_null_id" in o.extraction_flags


def test_occluded_and_unassigned():
    data = synthetic_response(unassigned=[{"id": "-BAR1-X", "box": [500, 900, 560, 960], "status": "ok"}])
    data["upper"][0]["status"] = "occluded"
    r = run(data)
    assert r.unassigned[0].obs_id == "X01" and "unassigned_observation" in codes(r, "X01")
    assert any(o.status == "occluded" and o.needs_review for o in r.upper)


def test_duplicate_detection():
    data = synthetic_response()
    data["upper"].append(dict(data["upper"][0]))
    r = run(data)
    assert len(r.upper) == 4  # not discarded
    assert sum("duplicate_detection" in o.issues for o in r.upper) == 2


def test_invalid_boxes_preserved_and_flagged():
    data = synthetic_response()
    data["upper"][0]["box"] = [500, 200, 100, 300]  # inverted
    data["upper"][1]["box"] = [0, 0, 5000, 10]  # out of range
    data["lower"][0]["box"] = [1, 2, 3]  # wrong length
    r = run(data)
    invalid = [o for o in r.upper + r.lower if not o.box_valid]
    assert len(invalid) == 3 and all(o.box_px is None and o.needs_review for o in invalid)
    assert {"box_inverted_or_empty", "box_out_of_range", "box_wrong_length"} <= codes(r)
    assert r.upper[-1].box_px is None  # invalid sorted last
    assert any(o.raw_box == [500, 200, 100, 300] for o in invalid)


def test_malformed_records_and_lists():
    r = run(synthetic_response(upper=["garbage", {"id": "-A-1", "box": [10, 10, 20, 20], "status": "weird"}],
                               lower="nope"))
    assert any("malformed_record" in o.extraction_flags for o in r.upper)
    assert any(o.status == "ambiguous" and "status_invalid" in o.extraction_flags for o in r.upper)
    assert "lower_malformed" in codes(r) and r.status == ProcessingStatus.NEEDS_REVIEW


def test_exact_ocr_preserved():
    data = synthetic_response()
    data["upper"][0]["id"] = "-bar1-L3/a"
    data["device"]["id"] = "  =A1+B2-K01 "
    r = run(data)
    assert "-bar1-L3/a" in [o.text for o in r.upper]
    assert r.device_id.text == "=A1+B2-K01"


def test_non_ascii_and_numeric_ids_flagged():
    data = synthetic_response()
    data["upper"][0]["id"] = "-BAR1\u2013L3"
    data["lower"][0]["id"] = 11
    r = run(data)
    assert "non_ascii_text" in codes(r) and "id_coerced" in codes(r)
    assert "-BAR1\u2013L3" in [o.text for o in r.upper]


def test_row_assignment_suspect():
    data = synthetic_response()
    data["upper"][0]["box"], data["lower"][0]["box"] = data["lower"][0]["box"], data["upper"][0]["box"]
    r = run(data)
    assert "row_assignment_suspect" in codes(r)


def test_device_id_missing_box():
    data = synthetic_response()
    data["device"]["id_box"] = None
    r = run(data)
    assert r.device_id.text == "BAR1" and r.device_id.box_px is None and "box_missing" in codes(r, "DEVICE_ID")


def test_model_issues_and_clamp_info():
    data = synthetic_response(issues=["label partly hidden"])
    data["device"]["box"] = [245, -2, 755, 725]
    r = run(data)
    assert "model_reported_issue" in codes(r)
    assert [i.severity for i in r.issues if i.code == "box_clamped"] == ["info"]
