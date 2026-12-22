import hashlib
import json
from dataclasses import replace

from tests.phase5.helpers import run, tb, two, v5
from validation.pilot_report import evaluate


def test_pilot_keeps_missing_and_corrupt_reports_in_denominators(tmp_path):
    report = run(v5(two(), two(), tag="pilot-report"))
    raw = report.to_json().encode()
    (tmp_path / "report.json").write_bytes(raw)
    manifest = {"version": "panelsight.pilot.v1", "cases": [
        {"id": "1", "expected_status": "FAIL", "expected_defects": ["WRONG_DEVICE_LABEL"],
         "report": "report.json", "report_sha256": hashlib.sha256(raw).hexdigest(), "action": "none"},
        {"id": "2", "expected_status": "PASS", "expected_defects": [],
         "report": "report.json", "report_sha256": "bad", "action": "retry"},
        {"id": "3", "expected_status": "FAIL", "expected_defects": ["MISSING_FERRULE"], "action": "recapture"},
    ]}
    path = tmp_path / "pilot.json"
    path.write_text(json.dumps(manifest))
    result = evaluate(path)
    assert result["false_match_rate"] == .5
    assert result["failure_rate"] == .666667
    assert result["defects"]["MISSING_FERRULE"]["recall"] == 0
    assert result["recapture_rate"] == .333333
    assert result["ocr_accuracy"] is None and result["abby_calls_per_crop"] is None


def test_pilot_matches_findings_by_device_and_position(tmp_path):
    reference = two()
    report = run(v5(reference, [replace(reference[0], label="X7"), reference[1]], tag="pilot-location"))
    raw = report.to_json().encode()
    (tmp_path / "report.json").write_bytes(raw)
    cases = []
    for key in ("REF-D01", "REF-D02"):
        cases.append({"id": key, "expected_status": "FAIL", "expected_defects": ["WRONG_DEVICE_LABEL"],
            "expected_findings": [{"code": "WRONG_DEVICE_LABEL", "device_key": key, "row": "label"}],
            "report": "report.json", "report_sha256": hashlib.sha256(raw).hexdigest()})
    path = tmp_path / "pilot.json"
    path.write_text(json.dumps({"version": "panelsight.pilot.v1", "cases": cases}))
    result = evaluate(path)
    assert result["defect_matching"] == "device_row_slots"
    defect = result["defects"]["WRONG_DEVICE_LABEL"]
    assert (defect["tp"], defect["fp"], defect["fn"]) == (1, 1, 1)


def test_pilot_distinguishes_ferrule_slots(tmp_path):
    reference = two()
    observed = list(reference)
    observed[0] = tb(100, 200, "X1", ["-X1-1", "BAD"], ["-X1-3", "-X1-4"])
    report = run(v5(reference, observed, tag="pilot-slot"))
    raw = report.to_json().encode()
    (tmp_path / "report.json").write_bytes(raw)
    case = {"id": "slot", "expected_status": "FAIL", "expected_defects": ["WRONG_FERRULE_ID"],
            "expected_findings": [{"code": "WRONG_FERRULE_ID", "device_key": "REF-D01",
                                   "row": "upper", "slot_ids": ["REF-D01-WU01"]}],
            "report": "report.json", "report_sha256": hashlib.sha256(raw).hexdigest()}
    path = tmp_path / "pilot.json"
    path.write_text(json.dumps({"version": "panelsight.pilot.v1", "cases": [case]}))
    defect = evaluate(path)["defects"]["WRONG_FERRULE_ID"]
    assert (defect["tp"], defect["fp"], defect["fn"]) == (0, 1, 1)
